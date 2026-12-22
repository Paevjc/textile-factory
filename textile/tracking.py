"""Compare stable camera views locally and send bounded events only while armed."""
import asyncio
import io
from collections import deque
from dataclasses import dataclass
from uuid import uuid4

from PIL import Image, ImageChops, ImageFilter
from starlette.concurrency import run_in_threadpool
from .models import MODEL, TRACKING_MODELS

SAMPLE_SECONDS = .25
SETTLE_SECONDS = 2.0
BASELINE_SECONDS = 1.0
MAX_MOTION_SECONDS = 15.0
MAX_SAMPLE_GAP = 1.0    # Time without fresh frames cannot establish stability.
MIN_CHANGE = .025       # Apply the same threshold to movement and final evidence.
BASELINE_TOLERANCE = .05  # Allow modest residual hand shake during initial framing.
MAX_CHANGE = .55
WIDTH, HEIGHT = 80, 60
SHIFT_RADIUS = 4        # modest translation, not rotation/pan/zoom compensation
# Prefer smaller offsets on equal scores; a fixed overlap makes scores comparable.
SHIFTS = sorted(((dx,dy) for dx in range(-SHIFT_RADIUS,SHIFT_RADIUS+1)
                 for dy in range(-SHIFT_RADIUS,SHIFT_RADIUS+1)),
                key=lambda xy: xy[0]**2+xy[1]**2)
INNER = (SHIFT_RADIUS,SHIFT_RADIUS,WIDTH-SHIFT_RADIUS,HEIGHT-SHIFT_RADIUS)


def thumbnail(raw):
    """Smooth fine edges on analysis thumbnails only, keeping the original photos."""
    with Image.open(io.BytesIO(raw)) as image:
        if image.width * image.height > 16_000_000:
            raise ValueError("invalid image dimensions")
        # A half-pixel shift of stripes and seams can otherwise look like an
        # entire shirt moving even after the integer translation search.
        small=image.convert("L").resize((WIDTH,HEIGHT))
        return small.filter(ImageFilter.GaussianBlur(1.2))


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
    """Both endpoints must differ. A supplied movement frame must add evidence."""
    if len(photos) not in (2,3): return False
    views=list(map(thumbnail,photos))
    if not all(map(usable,views)) or not distinct(compare(views[0],views[-1])):
        return False
    return len(views)==2 or (distinct(compare(views[0],views[1])) and distinct(compare(views[1],views[2])))


def focus_views(before, after):
    """Find a padded, aligned close-up from the settled endpoints.

    The focus is a visual hint, not a segmentation or proof of a removal.
    Return None for diffuse changes; the model still sees the full frames.
    """
    a,b=thumbnail(before),thumbnail(after)
    pair=compare(a,b)
    if not distinct(pair):
        return None
    x1,y1,x2,y2=INNER
    residual=ImageChops.subtract(
        b.crop((x1+pair.dx,y1+pair.dy,x2+pair.dx,y2+pair.dy)),
        a.crop(INNER),offset=128)
    hist=residual.histogram()
    total=sum(hist)
    acc=0
    for centre,n in enumerate(hist):
        acc+=n
        if acc>=total/2: break
    mask=residual.point(lambda v: 255 if abs(v-centre)>22 else 0)
    box=mask.filter(ImageFilter.MedianFilter(3)).getbbox()
    if not box:
        return None
    # Include the collar/adjacent fabric instead of a tight silhouette of only
    # changed pixels. Crop in each original frame's coordinate system.
    l,t,r,d=box
    pad=max(4,round(max(r-l,d-t)*.18))
    box=(max(x1,x1+l-pad),max(y1,y1+t-pad),
         min(x2,x1+r+pad),min(y2,y1+d+pad))
    l,t,r,d=box
    if (r-l)*(d-t)>.65*WIDTH*HEIGHT:
        return None
    crops=[]
    for raw,dx,dy in ((before,0,0),(after,pair.dx,pair.dy)):
        with Image.open(io.BytesIO(raw)) as image:
            w,h=image.size
            crop=(round((l+dx)*w/WIDTH),round((t+dy)*h/HEIGHT),
                  round((r+dx)*w/WIDTH),round((d+dy)*h/HEIGHT))
            crops.append(image.convert("RGB").crop(crop))
    return tuple(crops)


class SequenceDetector:
    """Lock the camera framing once and compare successive settled wardrobe states."""
    def __init__(self):
        self.reset()

    def reset(self):
        """Only arming or an explicit retake starts baseline acquisition."""
        self.baseline=None
        self.scene=None
        self.realign=False
        self.anchor=None
        self.samples=deque(maxlen=24)
        self.previous=None
        self.started=None
        self.change_at=None
        self.stable_at=None
        self.phase="Waiting for a steady baseline"
        self.metrics={"baseline_ready":False,"change_percent":None,"raw_change_percent":None,
                      "shift_x":0,"shift_y":0,"stable_seconds":0.0,"movement_seconds":0.0}

    def _pause(self, reason):
        """Do not learn a hand, a covered lens or an unrelated scene as the wardrobe."""
        self.realign=self.baseline is not None
        self.anchor=None
        self.started=None
        self.samples.clear()
        self.metrics=dict(self.metrics,stable_seconds=0.0,movement_seconds=0.0)
        self.phase=reason+(" — return to the locked view or retake the baseline"
                           if self.realign else " — waiting for a clear view")

    def _report(self, pair, t):
        self.metrics={"baseline_ready":self.baseline is not None,
                      "change_percent":round(pair.changed*100,1),
                      "raw_change_percent":round(pair.raw_changed*100,1),
                      "shift_x":pair.dx,"shift_y":pair.dy,
                      "stable_seconds":round(max(0,t-self.stable_at),1),
                      "movement_seconds":round(t-self.started,1) if self.started is not None else 0.0}

    def sample(self, frame):
        """Freeze the baseline until fresh samples confirm one persistent deviation."""
        t=frame.received
        if self.previous is not None:
            if t<=self.previous: return None
            if t-self.previous>MAX_SAMPLE_GAP:
                # Keep the last settled scene, but do not splice motion across a feed stall.
                self.anchor=None
                self.started=None
                self.samples.clear()
        self.previous=t
        pixels=thumbnail(frame.image)
        if not usable(pixels):
            self._pause("View obscured")
            return None
        if self.anchor is None:
            self.anchor=(frame,pixels); self.stable_at=t
        steady=compare(self.anchor[1],pixels)
        tolerance=BASELINE_TOLERANCE if self.baseline is None else MIN_CHANGE
        if steady.changed>=tolerance or steady.uncertain_shift:
            self.anchor=(frame,pixels); self.stable_at=t
        if self.baseline is None:
            if t-self.stable_at>=BASELINE_SECONDS:
                self.baseline=self.scene=(frame,pixels)
                self.phase="Monitoring · baseline ready"
                self.anchor=(frame,pixels); self.stable_at=t
            self._report(steady,t)
            return None

        from_before=compare(self.scene[1],pixels)
        self._report(from_before,t)
        delta=from_before.changed
        if delta<MIN_CHANGE:
            # Browsing that ends where it began must not supply the movement
            # photo for a later, unrelated change.
            self.started=None
            self.realign=False
            self.samples.clear()
            self.phase="Monitoring · baseline ready"
            return None
        if self.realign: return None
        if self.started is None:
            if from_before.uncertain_shift:
                self._pause("Camera shifted")
                return None
            self.started=t
            self.change_at=frame.captured_at
            self.samples.clear()
            self.anchor=(frame,pixels)
            self.stable_at=t
            self.phase="Movement detected"
        if t-self.started>MAX_MOTION_SECONDS:
            self._pause("Prolonged movement")
            return None
        # A hand or garment can temporarily fill much of the view. Preserve the
        # before frame instead of discarding it, but do not use incomparable
        # images as the movement evidence. Refuse a persistently reframed view.
        if distinct(from_before) and self.anchor[0] is frame:
            # Store changes of pose, not eight copies of the same settled view.
            self.samples.append((frame,pixels,delta))
        if t-self.stable_at<SETTLE_SECONDS:
            self.phase="Movement detected · waiting for settled view"
            return None
        # The framing reference never walks along with a handheld camera. The
        # last distinct scene is separate so a return still has a valid Before.
        framing=from_before if self.scene is self.baseline else compare(self.baseline[1],pixels)
        if delta>MAX_CHANGE or from_before.uncertain_shift or framing.uncertain_shift:
            self._pause("Camera view changed")
            return None
        before=self.scene
        self.scene=self.anchor=(frame,pixels)
        self.started=None
        self.stable_at=t
        self.phase="Monitoring · baseline ready"
        samples=list(self.samples)
        self.samples.clear()
        # A quick change between samples may have no usable movement photograph.
        candidates=[]
        for f,p,change in samples:
            following=compare(p,pixels)
            if distinct(following):
                candidates.append((min(change,following.changed),f))
        if candidates:
            return before[0],max(candidates,key=lambda x:x[0])[1],frame
        return before[0],frame


class LiveTracker:
    """Keep one inference in flight and retain at most one further settled change."""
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
        self.model=None
        self.confidence=None

    def status(self):
        return {"enabled":self.enabled,"processing":self.processing,"message":self.message,
                "event_id":self.event_id,"result":self.result,"frame_count":len(self.frames),
                "motion":self.detector.metrics,"model":self.model,"confidence":self.confidence}

    def start(self, model=None, confidence=None):
        """Pin model and match threshold for the session, including queued work."""
        if self.task and not self.task.done():
            raise ValueError("Tracking is already running or finishing an event.")
        if not self.wardrobe.model:
            raise ValueError("Cloud mode is required for automatic identity tracking.")
        configured=getattr(self.wardrobe.model,"model",MODEL)
        if model is not None and model not in (*TRACKING_MODELS,configured):
            raise ValueError("Choose Sol, Astra or the configured model.")
        default=self.wardrobe.track_threshold
        if confidence is not None and confidence not in (.80,.85,.90,.95,default):
            raise ValueError("Choose a listed confidence setting or the configured default.")
        self.camera.preview_frame()
        self.model=model or configured
        self.confidence=default if confidence is None else confidence
        self.enabled=True
        self.result=None
        self.frames=()
        self.event_id=None
        self.detector.reset()
        self.message=self.detector.phase
        self.task=asyncio.create_task(self.run())
        return self.status()

    def retake(self):
        """Request a fresh local baseline without submitting images or editing inventory."""
        if not self.enabled or self.processing or self.detector.baseline is None:
            raise ValueError("Wait for an active, idle tracker with a locked baseline.")
        self.camera.preview_frame()
        # An in-flight sample keeps its original detector. Its result will be discarded.
        self.detector=SequenceDetector()
        self.frames=()
        self.event_id=None
        self.result=None
        self.message=self.detector.phase
        return self.status()

    def stop(self):
        self.enabled=False
        self.message="Finishing current event" if self.processing else "Tracking stopped"
        return self.status()

    async def _analyze(self, area, sequence, changed_at):
        """Publish the same evidence that the service evaluates for this event."""
        if not self.enabled: return
        self.processing=True
        self.event_id=str(uuid4())
        self.frames=tuple(f.image for f in sequence)
        self.result=None
        self.message="Comparing baseline and settled change"
        try:
            self.result=await run_in_threadpool(self.wardrobe.track_change,self.event_id,area,
                sequence[-1].captured_at,self.frames,changed_at=changed_at,model=self.model,
                confidence=self.confidence)
            self.message=self.result["reason"]
            if self.result["status"] in {"limit","unconfigured","failed"}:
                self.enabled=False
        except Exception:
            self.enabled=False
            self.message="Analysis failed. Check configuration before restarting."
        finally:
            self.processing=False

    async def run(self):
        """Continue observing while the provider works. Never submit after disarming."""
        previous=None
        analysis=None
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
                detector=self.detector
                try:
                    sequence=await run_in_threadpool(detector.sample,frame)
                except (OSError,ValueError,Image.DecompressionBombError):
                    self.enabled=False; self.message="Invalid preview frame — tracking stopped"; break
                if not self.enabled or session is not self.camera.active: break
                if detector is not self.detector: continue
                if not self.processing: self.message=self.detector.phase
                if not sequence: continue
                if analysis:
                    await analysis
                    if not self.enabled or session is not self.camera.active: break
                if detector is self.detector:
                    analysis=asyncio.create_task(self._analyze(area,sequence,detector.change_at))
        finally:
            self.enabled=False
            if analysis: await analysis
            self.processing=False
            if self.message=="Finishing current event": self.message="Tracking stopped"
