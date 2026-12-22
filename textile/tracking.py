"""Preview-only motion tracker: bounded RAM, no network until a settled sequence."""
import asyncio
import io
from collections import deque
from dataclasses import dataclass
from uuid import uuid4

from PIL import Image, ImageChops
from starlette.concurrency import run_in_threadpool

SAMPLE_SECONDS = .25
SETTLE_SECONDS = 2.0
BASELINE_SECONDS = 1.0
MAX_MOTION_SECONDS = 15.0
MIN_CHANGE = .025       # distinct evidence, not a camera shake trigger
STABLE_CHANGE = .05     # tolerate small residual movement while establishing/settling
START_CHANGE = .05
MAX_CHANGE = .55
WIDTH, HEIGHT = 80, 60
SHIFT_RADIUS = 4        # modest translation, not rotation/pan/zoom compensation
# Prefer smaller offsets on equal scores; a fixed overlap makes scores comparable.
SHIFTS = sorted(((dx,dy) for dx in range(-SHIFT_RADIUS,SHIFT_RADIUS+1)
                 for dy in range(-SHIFT_RADIUS,SHIFT_RADIUS+1)),
                key=lambda xy: xy[0]**2+xy[1]**2)
INNER = (SHIFT_RADIUS,SHIFT_RADIUS,WIDTH-SHIFT_RADIUS,HEIGHT-SHIFT_RADIUS)


def thumbnail(raw):
    with Image.open(io.BytesIO(raw)) as image:
        if image.width * image.height > 16_000_000:
            raise ValueError("invalid image dimensions")
        return image.convert("L").resize((WIDTH,HEIGHT))


def _comparison(reference, candidate):
    # Signed grayscale difference centered on 128; saturation only affects extreme
    # values. Median removal rejects uniform brightness drift. Clipped mean loss
    # prevents the changing garment from dominating the global-shift search.
    h=ImageChops.subtract(candidate,reference,offset=128).histogram()
    total=sum(h)
    cumulative=0
    for centre,n in enumerate(h):
        cumulative+=n
        if cumulative>=total/2: break
    changed=sum(n for i,n in enumerate(h) if abs(i-centre)>22)/total
    loss=sum(min(abs(i-centre),32)*n for i,n in enumerate(h))/total
    return changed,loss


@dataclass(frozen=True)
class Comparison:
    changed: float
    raw_changed: float
    dx: int
    dy: int

    @property
    def uncertain_shift(self):
        # If the optimum hits the search boundary and still has substantial
        # residual change, we cannot establish comparable framing safely.
        return max(abs(self.dx),abs(self.dy))==SHIFT_RADIUS and self.changed>=MIN_CHANGE


def compare(a,b):
    reference=a.crop(INNER)
    raw,loss=_comparison(reference,b.crop(INNER))
    best=(loss,raw,0,0)
    # A negligible unaligned residual cannot be a qualifying removal; skip
    # registration on the common identical/stationary frame path.
    if raw<.002 and loss<.5:
        return Comparison(raw,raw,0,0)
    x1,y1,x2,y2=INNER
    for dx,dy in SHIFTS[1:]:
        changed,score=_comparison(reference,b.crop((x1+dx,y1+dy,x2+dx,y2+dy)))
        if (score,changed)<best[:2]:
            best=(score,changed,dx,dy)
    return Comparison(best[1],raw,best[2],best[3])


def usable(pixels):
    low,high=pixels.getextrema()
    h=pixels.histogram()
    return high-low>=12 and sum(h[9:247])>=WIDTH*HEIGHT*.1


def distinct(pair):
    return MIN_CHANGE<=pair.changed<=MAX_CHANGE and not pair.uncertain_shift


def valid_sequence(photos):
    if len(photos)!=3: return False
    a,b,c=map(thumbnail,photos)
    return all(map(usable,(a,b,c))) and all(distinct(compare(x,y)) for x,y in ((a,c),(a,b),(b,c)))


class SequenceDetector:
    """Freeze the before view and ignore modest hand shake before and during events."""
    def __init__(self):
        self.reset()

    def reset(self):
        self.baseline=None
        self.anchor=None
        self.samples=deque(maxlen=24)
        self.started=None
        self.stable_at=None
        self.phase="Waiting for a steady baseline"
        self.metrics={"baseline_ready":False,"change_percent":None,"raw_change_percent":None,
                      "shift_x":0,"shift_y":0,"stable_seconds":0.0,"movement_seconds":0.0}

    def _report(self, pair, t):
        self.metrics={"baseline_ready":self.baseline is not None,
                      "change_percent":round(pair.changed*100,1),
                      "raw_change_percent":round(pair.raw_changed*100,1),
                      "shift_x":pair.dx,"shift_y":pair.dy,
                      "stable_seconds":round(max(0,t-self.stable_at),1),
                      "movement_seconds":round(t-self.started,1) if self.started is not None else 0.0}

    def sample(self, frame):
        pixels=thumbnail(frame.image)
        t=frame.received
        if not usable(pixels):
            self.reset(); self.phase="View obscured — waiting for a clear baseline"
            return None
        if self.anchor is None:
            self.anchor=(frame,pixels); self.stable_at=t
            return None
        steady=compare(self.anchor[1],pixels)
        if steady.changed>=STABLE_CHANGE or steady.uncertain_shift:
            self.anchor=(frame,pixels); self.stable_at=t
        if self.baseline is None:
            if t-self.stable_at>=BASELINE_SECONDS:
                self.baseline=(frame,pixels); self.phase="Monitoring · baseline ready"
                self.anchor=(frame,pixels); self.stable_at=t
            self._report(steady,t)
            return None

        from_before=compare(self.baseline[1],pixels)
        self._report(from_before,t)
        delta=from_before.changed
        if self.started is None:
            if from_before.uncertain_shift:
                self.reset(); self.phase="Camera shifted — acquiring a new baseline"
                return None
            if delta<START_CHANGE:
                # Recenter only if the best alignment shows negligible change.
                # Do not quietly move the baseline forward during real motion.
                if delta<MIN_CHANGE and max(abs(from_before.dx),abs(from_before.dy))>=3:
                    self.baseline=(frame,pixels)
                    self.anchor=(frame,pixels); self.stable_at=t
                return None
            self.started=t
            self.samples.clear()
            self.stable_at=t
            self.phase="Movement detected"
        if t-self.started>MAX_MOTION_SECONDS:
            self.reset(); self.phase="Prolonged movement — acquiring a new baseline"
            return None
        # A hand or garment can temporarily fill much of the view. Preserve the
        # before frame instead of discarding it, but do not use incomparable
        # images as the movement evidence. Refuse a persistently reframed view.
        if distinct(from_before):
            self.samples.append((frame,pixels))
        if t-self.stable_at<SETTLE_SECONDS:
            self.phase="Movement detected · waiting for settled view"
            return None
        if delta>MAX_CHANGE or from_before.uncertain_shift:
            self.reset(); self.phase="Camera view changed — acquiring a new baseline"
            return None
        before=self.baseline
        # A valid middle has meaningful residual differences from BEFORE and
        # AFTER, even after translation compensation.
        candidates=[]
        for f,p in self.samples:
            prev=compare(before[1],p)
            following=compare(p,pixels)
            if distinct(prev) and distinct(following):
                candidates.append((min(prev.changed,following.changed),f))
        middle=max(candidates,key=lambda x:x[0],default=(0,None))
        self.reset()
        if delta<MIN_CHANGE or middle[1] is None:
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
                "event_id":self.event_id,"result":self.result,"frame_count":len(self.frames),
                "motion":self.detector.metrics}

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
                except (OSError,ValueError,Image.DecompressionBombError):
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
