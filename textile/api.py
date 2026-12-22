import os
from datetime import datetime, timezone
from pathlib import Path
from uuid import UUID
from fastapi import FastAPI, File, Form, UploadFile, Request, Header, HTTPException
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from PIL import UnidentifiedImageError, Image
from starlette.concurrency import run_in_threadpool
from .schemas import Area, Resolution, PutAway, Favorite, Plan, Wear, Suggestion, now, timestamp
from .service import Wardrobe, MAX_BYTES
from .models import Astra, MODEL
from .demo import scenario

def create_app(root=None, model=None, threshold=None):
    if model is None and os.environ.get("TEXTILE_MODE","offline")=="cloud":
        model=Astra()
    if threshold is None and os.environ.get("TEXTILE_AUTO_CONFIDENCE"):
        threshold=float(os.environ["TEXTILE_AUTO_CONFIDENCE"])
    w=Wardrobe(root or os.environ.get("TEXTILE_DATA_DIR","data"),model,threshold)
    # Single-worker prototype: interrupted requests are retryable after restart.
    with w.store.tx() as c: c.execute("UPDATE captures SET status='failed' WHERE status='processing'")
    app=FastAPI(title="Textile Factory",version="0.1.0")
    app.state.wardrobe=w
    static=Path(__file__).resolve().parents[1]/"static"
    app.mount("/static",StaticFiles(directory=static),name="static")
    app.mount("/images",StaticFiles(directory=w.store.root/"images"),name="images")
    @app.exception_handler(ValueError)
    @app.exception_handler(UnidentifiedImageError)
    @app.exception_handler(Image.DecompressionBombError)
    async def invalid(_request,exc):
        return JSONResponse({"detail":str(exc)[:200]},status_code=400)
    @app.get("/")
    def index(): return FileResponse(static/"index.html")
    @app.get("/health")
    def health(): return {"status":"ok","mode":"cloud" if w.model else "offline","model":MODEL if w.model else None,"auto_confidence":w.threshold}
    @app.get("/api/state")
    def state(): return w.state()
    @app.post("/api/areas")
    def create_area(a:Area): return {"id":w.add_area(a)}
    @app.post("/api/captures")
    async def captures(capture_id:UUID=Form(...),area_id:str=Form(...),source:str=Form(...),
                       captured_at:str=Form(...),files:list[UploadFile]=File(...)):
        if source not in {"phone","setup","camera"}: raise HTTPException(400,"invalid source")
        if not 1<=len(files)<=4: raise HTTPException(400,"1–4 images required")
        raw=[await f.read(MAX_BYTES+1) for f in files]
        try: return await run_in_threadpool(w.capture,str(capture_id),area_id,source,captured_at,raw)
        except (ValueError,UnidentifiedImageError,Image.DecompressionBombError): raise
        except Exception: raise HTTPException(502,"capture processing failed; check model configuration and retry same capture ID")
    @app.post("/api/camera/{area_id}")
    async def camera(area_id:str,request:Request,x_capture_id:UUID=Header(...)):
        if request.headers.get("content-type","").split(";")[0]!="image/jpeg": raise HTTPException(415,"JPEG required")
        raw=bytearray()
        async for chunk in request.stream():
            raw.extend(chunk)
            if len(raw)>MAX_BYTES: raise HTTPException(413,"image too large")
        # Use receipt time for ESP32; retry keeps the original receipt timestamp.
        with w.lock:
            with w.store.tx() as c:
                existing=c.execute("SELECT captured_at FROM captures WHERE id=?",(str(x_capture_id),)).fetchone()
            at=existing["captured_at"] if existing else now()
        try: return await run_in_threadpool(w.capture,str(x_capture_id),area_id,"camera",at,[bytes(raw)])
        except (ValueError,UnidentifiedImageError,Image.DecompressionBombError): raise
        except Exception: raise HTTPException(502,"capture processing failed")
    @app.post("/api/reviews/{i}")
    def resolve(i:str,r:Resolution): w.resolve(i,r); return {"ok":True}
    @app.post("/api/garments/{g}/put-away")
    def put_away(g:str,p:PutAway):
        at=timestamp(p.occurred_at.isoformat()) if p.occurred_at else now()
        if datetime.fromisoformat(at)>datetime.now(timezone.utc): raise ValueError("future event")
        w.put_away(g,p.area_id,at); return {"ok":True}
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
