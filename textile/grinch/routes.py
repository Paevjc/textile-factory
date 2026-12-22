"""Loopback-only setup, monitoring and owner feedback for Scan."""
import asyncio
import base64
import time
from typing import Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import StrictBool
from starlette.concurrency import run_in_threadpool

from ..motion import can_manage
from ..schemas import Strict, TrackingStart
from ..service import jpeg
from . import assets, notify
from .hands import MIN_SAMPLES, Observation, compare


class Arm(TrackingStart):
    consent: StrictBool
    background: StrictBool = False
    phone: StrictBool = False


class Enrollment(Strict):
    token: UUID


class Feedback(Strict):
    id: UUID
    choice: Literal["mine", "other", "dismiss"]


async def local_console(request: Request, response: Response):
    """Keep calibration photos, measurements and controls on the local console."""
    if not can_manage(request):
        raise HTTPException(403, "Use the local console for Grinch mode.")
    response.headers["Cache-Control"] = "no-store"
    response.headers["Cross-Origin-Resource-Policy"] = "same-origin"


def grinch_router(tracker):
    router = APIRouter(prefix="/api/grinch", dependencies=[Depends(local_console)])
    profile = tracker.profile

    @router.get("/status")
    async def status():
        """Never serialize owner vectors, camera addresses or notification settings."""
        return {"armed": tracker.armed, "background": tracker.feed is not None,
                "ready": profile.ready, "detector": bool(tracker.vision) or assets.installed(),
                "counts": {side: len(items) for side, items in profile.hands.items()},
                "minimum": MIN_SAMPLES, "events": profile.events(),
                "phone": notify.configured(), "error": profile.error or tracker.warning}

    def discard(token):
        # An older timeout must never clear a newer diagnostic.
        if tracker.sample and tracker.sample[0] == token:
            tracker.sample = None

    @router.post("/sample")
    async def sample():
        """Show the exact frame that produced the landmarks. Hold only its vector."""
        if tracker.setup.locked():
            raise ValueError("Wait for setup to finish.")
        async with tracker.setup:
            tracker.require_idle()
            tracker.sample = None
            session = tracker.camera.active
            frame = tracker.camera.preview_frame()
            await tracker.load_vision()
            reason = None
            try:
                hand = await run_in_threadpool(tracker.vision.detect, frame.image)
                preview = await run_in_threadpool(jpeg, frame.image)
                # Once calibrated, the same button doubles as a local-only trial.
                if hand.features and profile.ready:
                    await asyncio.sleep(.2)
                    other = tracker.camera.preview_frame()
                    observations = [hand]
                    if other.received > frame.received and other.image != frame.image:
                        observations.append(await run_in_threadpool(tracker.vision.detect, other.image))
                    verdict = compare(observations, profile.hands)
                    reason = {"match": "Similar to your profile.", "mismatch": "Outside your profile.",
                              "uncertain": "Comparison unclear. Try another reach."}[verdict]
            except Exception:
                raise ValueError("Could not inspect this camera frame.") from None
            if session is not tracker.camera.active or session["stop"]:
                raise ValueError("Preview ended. Check another frame.")
            token = None
            if hand.features:
                token = uuid4()
                tracker.sample = (token, time.monotonic()+60, session, Observation(hand.side, hand.features))
                asyncio.get_running_loop().call_later(60, discard, token)
            return {"preview": "data:image/jpeg;base64," + base64.b64encode(preview).decode(),
                    "points": hand.points, "side": hand.side, "reason": reason or hand.reason, "token": token}

    @router.post("/enroll")
    async def enroll(config: Enrollment):
        """Accept a single fresh server observation, never a client-supplied vector."""
        tracker.require_idle()
        item = tracker.sample
        if (not item or item[0] != config.token or item[1] <= time.monotonic()
                or item[2] is not tracker.camera.active or item[2]["stop"]):
            raise ValueError("Hand sample expired. Check another frame.")
        tracker.sample = None
        profile.save(profile.updated(item[3]), profile.checks)
        return await status()

    @router.post("/arm")
    async def arm(config: Arm):
        if not config.consent:
            raise ValueError("Explicit consent is required for Grinch mode.")
        return await tracker.arm(config)

    @router.post("/stop")
    async def stop():
        return tracker.stop()

    @router.post("/leave")
    async def leave():
        """Only a separately armed server stream can survive Scan navigation."""
        if tracker.feed is None:
            return tracker.stop()
        return tracker.status()

    @router.post("/feedback")
    async def feedback(config: Feedback):
        profile.feedback(str(config.id), config.choice)
        return await status()

    @router.post("/reset")
    async def reset():
        tracker.require_idle()
        if tracker.setup.locked():
            raise ValueError("Wait for setup to finish.")
        tracker.sample = tracker.warning = None
        profile.reset()
        return await status()

    return router
