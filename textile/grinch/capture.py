"""Collect extra local hand views without changing the cloud garment sequence."""
import asyncio
from collections import deque
from threading import Lock

from ..tracking import MAX_MOTION_SECONDS, MAX_SAMPLE_GAP, SequenceDetector
from .hands import Observation, compare

MAX_BUFFER = 12 * 1024 * 1024
MAX_VIEWS = 12


class ReachDetector(SequenceDetector):
    """Freeze one time-aligned burst before the tracker waits for a prior event."""
    def __init__(self):
        super().__init__()
        self.lock = Lock()
        self.recent = deque()
        self.batch = ()

    def remember(self, frame):
        """Bound full-size JPEG references by bytes, time and count."""
        with self.lock:
            if self.recent and frame.received <= self.recent[-1].received:
                return
            self.recent.append(frame)
            size = sum(len(f.image) for f in self.recent)
            while (size > MAX_BUFFER or len(self.recent) > 160 or
                   frame.received - self.recent[0].received > MAX_MOTION_SECONDS):
                size -= len(self.recent.popleft().image)

    async def collect(self, camera, session):
        """Read only the existing camera's latest frame, at up to 8 Hz."""
        while session and camera.active is session and not session["stop"]:
            if camera.latest:
                self.remember(camera.latest)
            await asyncio.sleep(.125)

    def sample(self, frame):
        """The base detector alone decides whether a settled change occurred."""
        previous, settled_since = self.previous, self.stable_at
        self.remember(frame)
        sequence = super().sample(frame)
        with self.lock:
            # A stall, returned view or detector reset invalidates preceding hands.
            if previous is None or frame.received - previous > MAX_SAMPLE_GAP:
                while self.recent and self.recent[0].received < frame.received:
                    self.recent.popleft()
            if self.started is None:
                burst = []
                while self.recent and self.recent[0].received <= frame.received:
                    item = self.recent.popleft()
                    if sequence and item.received <= settled_since:
                        burst.append(item.image)
                if sequence:
                    # Skip the settling interval including its repeated observations.
                    self.batch = select_views(burst)
        return sequence

    def take(self):
        """Release the frozen JPEGs before the next event starts collecting."""
        batch, self.batch = self.batch, ()
        return batch


def select_views(views):
    """Use distinct frames distributed across the movement, never duplicate votes."""
    unique = list(dict.fromkeys(views))
    if len(unique) <= MAX_VIEWS:
        return tuple(unique)
    return tuple(unique[round(i*(len(unique)-1)/(MAX_VIEWS-1))] for i in range(MAX_VIEWS))


def inspect(detector, views, profiles):
    """Run only on a worker thread. Keep no landmarks or images for feedback."""
    observations = [detector.detect(raw) for raw in views]
    verdict = compare(observations, profiles)
    sample = None
    if verdict != "uncertain":
        first = next(item for item in observations if item.features)
        sample = Observation(first.side, first.features)
    return verdict, sample
