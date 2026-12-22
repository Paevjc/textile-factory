import os
import re
from datetime import datetime, timezone
from pathlib import Path
from uuid import UUID
from fastapi import FastAPI, File, Form, UploadFile, Request, Header, HTTPException
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse, Response
from starlette.background import BackgroundTask
from fastapi.staticfiles import StaticFiles
from PIL import UnidentifiedImageError, Image
from starlette.concurrency import run_in_threadpool
from .schemas import Area, Resolution, PutAway, Favorite, Plan, Wear, Suggestion, now, timestamp
from .service import Wardrobe, MAX_BYTES, jpeg
from .flats import illustration
from .schemas import Category, TrackingStart, TrackingResolution
from .models import Astra, MODEL
from .demo import scenario, load_approved_shirts
from .tracking import LiveTracker
from .camera import CameraManager, CameraConnection, CameraSnapshot, CameraError
from .motion import motion_router, LOCAL, can_manage

def create_app(root=None, model=None, threshold=None, camera_transport=None):
    if model is None and os.environ.get("TEXTILE_MODE","offline")=="cloud":
        model=Astra()
    if threshold is None and os.environ.get("TEXTILE_AUTO_CONFIDENCE"):
        threshold=float(os.environ["TEXTILE_AUTO_CONFIDENCE"])
    w=Wardrobe(root or os.environ.get("TEXTILE_DATA_DIR","data"),model,threshold)
    # Single-worker prototype: interrupted requests are retryable after restart.
    with w.store.tx() as c: c.execute("UPDATE captures SET status='failed' WHERE status='processing'")
    app=FastAPI(title="Textile Factory",version="0.4.0")
    camera_lan=os.getenv("TEXTILE_CAMERA_LAN")=="1"
    app.include_router(motion_router(w,camera_lan))
    if camera_lan:
        # In camera-only LAN mode the catalog, photos, manual capture and UI stay on loopback.
        @app.middleware("http")
        async def camera_only(request:Request,call_next):
            local=request.client and request.client.host in LOCAL and request.url.hostname in LOCAL
            event=request.method=="POST" and re.fullmatch(r"/api/camera/[A-Za-z0-9_-]{1,36}/events",request.url.path)
            if not local and not event:
                return JSONResponse({"detail":"local access only"},status_code=403)
            return await call_next(request)
    live=CameraManager(camera_transport)
    tracker=LiveTracker(live,w)
    app.state.live_tracker=tracker
    app.state.live_camera=live
    app.state.wardrobe=w
    static=Path(__file__).resolve().parents[1]/"static"
    app.mount("/static",StaticFiles(directory=static),name="static")
    app.mount("/images",StaticFiles(directory=w.store.root/"images"),name="images")
    @app.exception_handler(ValueError)
    @app.exception_handler(UnidentifiedImageError)
    @app.exception_handler(Image.DecompressionBombError)
    async def invalid(_request,exc):
        return JSONResponse({"detail":str(exc)[:200]},status_code=400)
    @app.exception_handler(CameraError)
    async def camera_error(_request,exc):
        return JSONResponse({"detail":str(exc)},status_code=exc.status)
    @app.get("/")
    def index(): return FileResponse(static/"index.html")
    @app.get("/health")
    def health(): return {"status":"ok","mode":"cloud" if w.model else "offline","model":getattr(w.model,"model",MODEL) if w.model else None,"auto_confidence":w.threshold,"track_confidence":w.track_threshold,"track_limit":w.track_limit}
    @app.get("/api/state")
    def state(): return w.state()
    @app.post("/api/areas")
    def create_area(a:Area): return {"id":w.add_area(a)}
    @app.post("/api/garments/import-references")
    def import_references(request:Request):
        if not can_manage(request): raise HTTPException(403,"Import references from the local console")
        return load_approved_shirts(w)
    @app.post("/api/garments/{g}/availability")
    def availability(g:UUID, request:Request, available:bool=Form(...)):
        if not can_manage(request): raise HTTPException(403,"Change availability from the local console")
        w.set_availability(str(g),available)
        return {"ok":True}
    @app.post("/api/garments/{g}/tracking-reference")
    def tracking_reference(g:UUID, request:Request, photo:UploadFile):
        if not can_manage(request): raise HTTPException(403,"Add references from the local console")
        return w.add_tracking_reference(str(g),photo.file.read(MAX_BYTES+1))
    @app.post("/api/garments/preview")
    def preview(photo:UploadFile, tolerance:int=Form(38,ge=0,le=180)):
        art,swatch=illustration(jpeg(photo.file.read(MAX_BYTES+1)),tolerance)
        return Response(art,media_type="image/png",headers={"X-Swatch":swatch,"Cache-Control":"no-store"})
    @app.post("/api/garments")
    def enroll(photo:UploadFile, category:Category=Form(...), area_id:str=Form("auto"),
               color:str=Form("",max_length=50), tolerance:int=Form(38,ge=0,le=180)):
        return {"id":w.enroll(photo.file.read(MAX_BYTES+1),category,color,area_id,tolerance)}
    @app.post("/api/captures")
    async def captures(capture_id:UUID=Form(...),area_id:str=Form("auto"),source:str=Form(...),
                       captured_at:str=Form(...),files:list[UploadFile]=File(...)):
        if source not in {"phone","setup","camera"}: raise HTTPException(400,"invalid source")
        if not 1<=len(files)<=4: raise HTTPException(400,"1–4 images required")
        raw=[await f.read(MAX_BYTES+1) for f in files]
        try: return await run_in_threadpool(w.capture,str(capture_id),area_id,source,captured_at,raw)
        except (ValueError,UnidentifiedImageError,Image.DecompressionBombError): raise
        except Exception: raise HTTPException(502,"capture processing failed; check model configuration and retry same capture ID")
    @app.post("/api/camera")
    @app.post("/api/camera/{area_id}")
    async def camera(request:Request,area_id:str="auto",x_capture_id:UUID=Header(...)):
        if request.headers.get("content-type","").split(";")[0]!="image/jpeg": raise HTTPException(415,"JPEG required")
        raw=bytearray()
        async for chunk in request.stream():
            raw.extend(chunk)
            if len(raw)>MAX_BYTES: raise HTTPException(413,"image too large")
        # Use receipt time for ESP32; retry keeps the original receipt timestamp.
        def ingest():
            with w.lock:
                with w.store.tx() as c:
                    existing=c.execute("SELECT captured_at FROM captures WHERE id=?",(str(x_capture_id),)).fetchone()
                at=existing["captured_at"] if existing else now()
                return w.capture(str(x_capture_id),area_id,"camera",at,[bytes(raw)])
        try: return await run_in_threadpool(ingest)
        except (ValueError,UnidentifiedImageError,Image.DecompressionBombError): raise
        except Exception: raise HTTPException(502,"capture processing failed")
    @app.get("/api/live-camera/status")
    async def live_status():
        return JSONResponse(live.status(),headers={"Cache-Control":"no-store","Cross-Origin-Resource-Policy":"same-origin"})

    @app.get("/api/live-camera/tracking")
    async def tracking_status(): return JSONResponse(tracker.status(),headers={"Cache-Control":"no-store"})
    @app.post("/api/live-camera/tracking/start")
    async def tracking_start(request:Request,config:TrackingStart | None=None):
        # Local console only; do not let a cross-site request arm paid monitoring.
        if not can_manage(request): raise HTTPException(403,"Start tracking from the local console")
        return tracker.start(config.model,config.confidence) if config else tracker.start()
    @app.post("/api/live-camera/tracking/baseline")
    async def retake_baseline(request:Request):
        """Only an explicit local request can discard the locked camera view."""
        if not can_manage(request): raise HTTPException(403,"Retake the baseline from the local console")
        return tracker.retake()
    @app.post("/api/live-camera/tracking/reviews/{event_id}")
    async def tracking_review(event_id:UUID,choice:TrackingResolution,request:Request):
        """Only the local console can confirm a camera suggestion."""
        if not can_manage(request): raise HTTPException(403,"Confirm changes from the local console")
        gid=str(choice.garment_id) if choice.garment_id else None
        result=await run_in_threadpool(w.resolve_tracking,str(event_id),choice.action,gid)
        # A later visit to Scan must reflect the user's decision for the displayed event.
        if tracker.event_id==str(event_id):
            tracker.result=result
        return result
    @app.post("/api/live-camera/tracking/stop")
    async def tracking_stop(): return tracker.stop()
    @app.get("/api/live-camera/tracking/frame/{event_id}/{index}")
    async def tracking_frame(event_id:UUID,index:int):
        if str(event_id)!=tracker.event_id or not 0<=index<len(tracker.frames): raise HTTPException(404,"Frame expired")
        return Response(tracker.frames[index],media_type="image/jpeg",headers={"Cache-Control":"no-store","Cross-Origin-Resource-Policy":"same-origin"})

    @app.get("/api/live-camera/test-frame")
    async def test_frame():
        return Response(live.preview_frame().image,media_type="image/jpeg",headers={"Cache-Control":"no-store"})

    @app.post("/api/removal-test")
    async def removal_test(files:list[UploadFile]=File(...)):
        if not 2<=len(files)<=3:
            raise ValueError("Provide before and after frames, with an optional removal frame in between")
        raw=[await f.read(MAX_BYTES+1) for f in files]
        try: return await run_in_threadpool(w.removal_test,raw)
        except (ValueError,UnidentifiedImageError,Image.DecompressionBombError): raise
        except Exception: raise HTTPException(502,"Test analysis failed; check model configuration and retry") from None

    @app.post("/api/live-camera/connect")
    async def live_connect(config:CameraConnection):
        if tracker.processing: raise CameraError("Wait for current tracking event.",409)
        tracker.stop()
        def check_area():
            with w.store.tx() as c:
                area=c.execute("SELECT visible FROM areas WHERE id=?",(config.area_id,)).fetchone()
            if not area or not area["visible"]:
                raise CameraError("Select a camera-visible storage area.",400)
        await run_in_threadpool(check_area)
        return await live.connect(config.ip,config.area_id)

    @app.post("/api/live-camera/stop")
    async def live_stop():
        tracker.stop()
        return live.stop()

    @app.post("/api/live-camera/disconnect")
    async def live_disconnect():
        tracker.stop()
        return live.disconnect()

    @app.get("/api/live-camera/stream")
    async def live_stream():
        frames,close=await live.open_stream()
        return StreamingResponse(frames,media_type="multipart/x-mixed-replace; boundary=textileframe",
            headers={"Cache-Control":"no-store","Cross-Origin-Resource-Policy":"same-origin","X-Content-Type-Options":"nosniff"},
            background=BackgroundTask(close))

    @app.post("/api/live-camera/snapshot")
    async def live_snapshot(request:CameraSnapshot):
        capture_id=str(request.capture_id)
        def existing_capture():
            with w.store.tx() as c:
                row=c.execute("SELECT area_id,source,status FROM captures WHERE id=?",(capture_id,)).fetchone()
                return dict(row) if row else None
        existing=await run_in_threadpool(existing_capture)
        if existing:
            if existing["area_id"]!=live.area_id or existing["source"]!="camera":
                raise CameraError("Capture ID does not belong to this camera area.",409)
            if existing["status"]=="processed":
                return {"id":capture_id,"status":"processed","duplicate":True}
            if existing["status"]=="processing":
                raise CameraError("Snapshot is still processing.",409)
            if not live.retry or live.retry[0]!=capture_id:
                raise CameraError("Retry frame expired. Take a new snapshot.",409)
        area,frame=await live.snapshot(capture_id)
        success=False
        try:
            result=await run_in_threadpool(w.capture,capture_id,area,"camera",frame.captured_at,[frame.image])
            success=True
            return result
        except (ValueError,UnidentifiedImageError,Image.DecompressionBombError):
            raise
        except Exception:
            raise CameraError("Snapshot processing failed. Retry the same snapshot after checking model configuration.") from None
        finally:
            live.finish_snapshot(success)
    @app.post("/api/reviews/{i}")
    def resolve(i:str,r:Resolution): w.resolve(i,r); return {"ok":True}
    @app.post("/api/garments/{g}/put-away")
    def put_away(g:str,p:PutAway):
        at=timestamp(p.occurred_at.isoformat()) if p.occurred_at else now()
        if datetime.fromisoformat(at)>datetime.now(timezone.utc): raise ValueError("future event")
        w.put_away(g,p.area_id,at); return {"ok":True}
    @app.delete("/api/garments/{g}")
    def delete_garment(g:UUID):
        if not w.delete_garment(str(g)): raise HTTPException(404,"Garment not found")
        return {"ok":True}
    @app.post("/api/recommend")
    def recommend(s:Suggestion): return {"outfits":w.recommend(s.occasion)}
    @app.post("/api/favorites")
    def favorite(f:Favorite): return {"id":w.favorite(f)}
    @app.post("/api/plans")
    def plan(p:Plan): w.plan(p); return {"ok":True}
    @app.post("/api/wear")
    def wear(p:Wear): return {"id":w.wear(p)}
    @app.post("/api/demo/{step}")
    def demo(step:str): return scenario(w,step)
    return app
