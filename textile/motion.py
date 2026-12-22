"""Opt-in ESP32 event uploads. Each visible storage area has its own session token."""
import json
import os
import secrets
from datetime import datetime, timedelta, timezone
from threading import Lock
from uuid import UUID

from fastapi import APIRouter, Header, HTTPException, Request
from fastapi.responses import JSONResponse
from PIL import Image
from starlette.concurrency import run_in_threadpool
from .service import MotionProcessingError

MAX_JPEG = 512 * 1024
LOCAL = {"127.0.0.1", "localhost", "::1"}
NO_STORE = {"Cache-Control": "no-store"}


def can_manage(request):
    """Keep pairing on the local console, including when listening on the LAN."""
    origin = request.headers.get("origin")
    return bool(request.client and request.client.host in LOCAL
                and request.url.hostname in LOCAL
                and request.headers.get("sec-fetch-site", "none") in {"same-origin", "none"}
                and (origin is None or origin == f"{request.url.scheme}://{request.url.netloc}"))


async def read_frames(request):
    """Accept only the bounded, ordered multipart batch produced by the sketch."""
    if request.headers.get("content-type", "").split(";")[0] != "multipart/form-data":
        raise HTTPException(415, "multipart JPEGs required")
    size = request.headers.get("content-length", "")
    if not size.isdecimal() or len(size) > 9 or int(size) > 3 * MAX_JPEG + 4096:
        raise HTTPException(413, "bounded Content-Length required")
    async with request.form(max_files=3, max_fields=0) as form:
        files = form.getlist("files")
        if set(form) != {"files"} or len(files) not in (2, 3):
            raise HTTPException(400, "send before, optional movement and after JPEGs")
        frames = []
        for item in files:
            raw = await item.read(MAX_JPEG + 1)
            if len(raw) > MAX_JPEG:
                raise HTTPException(413, "camera JPEG too large")
            if item.content_type != "image/jpeg" or not raw.startswith(b"\xff\xd8"):
                raise HTTPException(415, "camera frames must be JPEGs")
            frames.append(raw)
        return frames


def motion_router(wardrobe, camera_lan):
    router = APIRouter()
    tokens = {}
    # A slow model call should never delay revoking a token or checking status.
    pairing = Lock()

    def authorize(area_id, token):
        with pairing:
            expected = tokens.get(area_id)
            if not expected or not token.isascii() or not secrets.compare_digest(expected, token):
                raise HTTPException(403, "camera is not paired with this area")

    @router.get("/api/motion")
    def status(request: Request):
        """Show prior deliveries independently of the current pairing session."""
        with wardrobe.store.tx() as c:
            rows = c.execute("""
                WITH events AS (
                    SELECT area_id, captured_at, frames, status,
                           count(*) OVER (PARTITION BY area_id) AS total,
                           row_number() OVER (PARTITION BY area_id ORDER BY captured_at DESC) AS position
                    FROM captures WHERE source = 'motion'
                )
                SELECT a.id, a.name, e.captured_at, e.frames, e.status, e.total
                FROM areas a LEFT JOIN events e ON a.id=e.area_id AND e.position=1
                WHERE a.visible=1 ORDER BY a.name
            """).fetchall()
        with pairing:
            areas = [dict(area_id=r["id"], name=r["name"], enabled=r["id"] in tokens,
                          last_event_at=r["captured_at"], last_status=r["status"],
                          last_frame_count=len(json.loads(r["frames"] or "[]")), event_count=r["total"] or 0)
                     for r in rows]
        return JSONResponse(dict(areas=areas, can_manage=can_manage(request),
                                 lan_required=not camera_lan and os.getenv("TEXTILE_HOST", "127.0.0.1") in LOCAL), headers=NO_STORE)

    @router.get("/api/motion/notifications")
    def notifications():
        """Poll only counts. Unattended cameras can deliver while a form is open."""
        with wardrobe.store.tx() as c:
            reviews = c.execute("SELECT count(*) FROM reviews WHERE status='pending'").fetchone()[0]
            selections = c.execute("SELECT count(*) FROM suggestions WHERE confirmed=0 AND kind='selection'").fetchone()[0]
        return JSONResponse(dict(reviews=reviews, selections=selections), headers=NO_STORE)

    @router.post("/api/motion/{area_id}/enable")
    def enable(area_id: str, request: Request):
        """Return the per-area secret exactly once. Restarting clears all pairings."""
        if not can_manage(request):
            raise HTTPException(403, "pair cameras from localhost")
        with wardrobe.store.tx() as c:
            if not c.execute("SELECT 1 FROM areas WHERE id=? AND visible=1", (area_id,)).fetchone():
                raise HTTPException(400, "choose a camera-visible area")
        with pairing:
            if area_id in tokens:
                raise HTTPException(409, "disable this camera before pairing again")
            tokens[area_id] = token = secrets.token_urlsafe(32)
        return JSONResponse(dict(token=token, path=f"/api/camera/{area_id}/events"), headers=NO_STORE)

    @router.post("/api/motion/{area_id}/disable")
    def disable(area_id: str, request: Request):
        if not can_manage(request):
            raise HTTPException(403, "disable cameras from localhost")
        with pairing:
            tokens.pop(area_id, None)
        return {"ok": True}

    @router.post("/api/camera/{area_id}/events")
    async def receive(area_id: str, request: Request, x_capture_id: UUID = Header(),
                      x_event_age_ms: int = Header(ge=0, le=86400000)):
        """Date the event before upload and queue delays. Preserve that time on retry."""
        token = request.headers.get("x-camera-token", "")
        authorize(area_id, token)
        captured = datetime.now(timezone.utc) - timedelta(milliseconds=x_event_age_ms)
        frames = await read_frames(request)
        event_id = str(x_capture_id)

        def ingest():
            with wardrobe.lock:
                # A token may have been revoked while waiting for another camera.
                authorize(area_id, token)
                with wardrobe.store.tx() as c:
                    old = c.execute("SELECT captured_at FROM captures WHERE id=?", (event_id,)).fetchone()
                at = old["captured_at"] if old else captured.isoformat()
                return wardrobe.capture(event_id, area_id, "motion", at, frames)

        try:
            return await run_in_threadpool(ingest)
        except MotionProcessingError:
            raise HTTPException(502, "camera analysis failed") from None
        except (ValueError, OSError, Image.DecompressionBombError):
            raise HTTPException(400, "invalid camera images or reused capture ID") from None

    return router
