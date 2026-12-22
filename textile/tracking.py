"""Preview-only motion tracker: bounded RAM, no network until a settled sequence."""
import asyncio
import io
from collections import deque
from statistics import median
from uuid import uuid4

from PIL import Image
from starlette.concurrency import run_in_threadpool

SAMPLE_SECONDS = .25
SETTLE_SECONDS = 2.0
MAX_MOTION_SECONDS = 15.0
MIN_CHANGE = .025
MAX_CHANGE = .55


def thumbnail(raw):
    with Image.open(io.BytesIO(raw)) as image:
        if image.width * image.height > 16_000_000:
            raise ValueError("invalid image dimensions")
        return tuple(image.convert("L").resize((80,60)).get_flattened_data())


def distance(a,b):
    """Fraction of pixels substantially changed after normalizing global brightness."""
    offsets=[y-x for x,y in zip(a,b)]
    shift=median(offsets)
    return sum(abs(d-shift)>22 for d in offsets)/len(offsets)


def usable(pixels):
    return max(pixels)-min(pixels)>=12 and sum(8<p<247 for p in pixels)>=len(pixels)*.1


def valid_sequence(photos):
    if len(photos)!=3: return False
    a,b,c=map(thumbnail,photos)
    return all(map(usable,(a,b,c))) and all(MIN_CHANGE<=distance(x,y)<=MAX_CHANGE for x,y in ((a,c),(a,b),(b,c)))


class SequenceDetector:
    """Collect a before view, a distinct movement view and a settled after view."""
    def __init__(self):
        self.reset()

    def reset(self):
        self.baseline=None
        self.anchor=None
        self.samples=deque(maxlen=24)
        self.started=None
        self.stable_at=None
        self.phase="Waiting for a steady baseline"

    def sample(self, frame):
        pixels=thumbnail(frame.image)
        t=frame.received
        if not usable(pixels):
            self.reset(); self.phase="View obscured — waiting for a clear baseline"
            return None
        if self.anchor is None:
            self.anchor=(frame,pixels); self.stable_at=t
            return None
        if distance(self.anchor[1],pixels)>=MIN_CHANGE:
            self.anchor=(frame,pixels); self.stable_at=t
        if self.baseline is None:
            if t-self.stable_at>=1:
                self.baseline=(frame,pixels); self.phase="Monitoring · no change"
            return None
        delta=distance(self.baseline[1],pixels)
        if self.started is None:
            if delta<MIN_CHANGE: return None
            self.started=t
            self.samples.clear()
            self.phase="Movement detected"
        if t-self.started>MAX_MOTION_SECONDS or delta>MAX_CHANGE:
            self.reset(); self.phase="Large or prolonged movement — resetting baseline"
            return None
        self.samples.append((frame,pixels))
        if t-self.stable_at<SETTLE_SECONDS:
            self.phase="Movement detected · waiting for settled view"
            return None
        before=self.baseline
        candidates=[(min(distance(before[1],p),distance(p,pixels)),f) for f,p in self.samples]
        middle=max(candidates,key=lambda x:x[0],default=(0,None))
        self.reset()
        # The after image must be distinct from both before and movement. A brief
        # browse, an empty/covered lens or missed middle frame must not trigger inference.
        if delta<MIN_CHANGE or middle[0]<MIN_CHANGE:
            self.phase="No supported removal sequence — monitoring again"
            return None
        return before[0],middle[1],frame


class LiveTracker:
    def __init__(self, camera, wardrobe):
        self.camera=camera
        self.wardrobe=wardrobe
        self.detector=SequenceDetector()
        self.task=None
        self.enabled=False
        self.processing=False
        self.message="Tracking stopped"
        self.result=None
        self.frames=()
        self.event_id=None

    def status(self):
        return {"enabled":self.enabled,"processing":self.processing,"message":self.message,
                "event_id":self.event_id,"result":self.result,"frame_count":len(self.frames)}

    def start(self):
        if self.task and not self.task.done():
            raise ValueError("Tracking is already running or finishing an event.")
        self.camera.preview_frame()
        if not self.wardrobe.model:
            raise ValueError("Cloud mode is required for automatic identity tracking.")
        self.enabled=True
        self.result=None
        self.frames=()
        self.event_id=None
        self.detector.reset()
        self.message=self.detector.phase
        self.task=asyncio.create_task(self.run())
        return self.status()

    def stop(self):
        self.enabled=False
        self.message="Finishing current event" if self.processing else "Tracking stopped"
        return self.status()

    async def run(self):
        previous=None
        session=self.camera.active
        area=self.camera.area_id
        try:
            while self.enabled:
                await asyncio.sleep(SAMPLE_SECONDS)
                if not self.enabled: break
                if session is not self.camera.active:
                    self.enabled=False; self.message="Preview ended — tracking stopped"; break
                try:
                    frame=self.camera.preview_frame()
                except Exception:
                    self.enabled=False; self.message="Fresh preview unavailable — tracking stopped"; break
                if frame.received==previous: continue
                previous=frame.received
                try:
                    sequence=await run_in_threadpool(self.detector.sample,frame)
                except (OSError,ValueError):
                    self.enabled=False; self.message="Invalid preview frame — tracking stopped"; break
                if not self.enabled: break
                self.message=self.detector.phase
                if not sequence: continue
                self.processing=True
                self.event_id=str(uuid4())
                self.frames=tuple(f.image for f in sequence)
                self.result=None
                self.message="Analyzing settled removal sequence"
                try:
                    self.result=await run_in_threadpool(self.wardrobe.track_removal,self.event_id,area,
                        sequence[-1].captured_at,self.frames)
                    self.message=self.result["reason"]
                    if self.result["status"] in {"limit","unconfigured","failed"}:
                        self.enabled=False
                    # Let the result stay visible during the next monitoring cycle.
                except Exception:
                    self.enabled=False
                    self.message="Tracking stopped: analysis failed. Check configuration before restarting."
                finally:
                    self.processing=False
                    self.detector.reset()
        finally:
            self.enabled=False
            self.processing=False
            if self.message=="Finishing current event": self.message="Tracking stopped"
