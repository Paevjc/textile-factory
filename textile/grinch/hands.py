"""Local, experimental hand similarity. Landmarks cannot establish identity."""
import io
import math
from dataclasses import dataclass
from statistics import mean, median

from PIL import Image, ImageFilter, ImageStat

MIN_SAMPLES = 10  # Enrol each side independently.
FEATURE_COUNT = 10


@dataclass(frozen=True)
class Observation:
    """Only a clear single hand has features. Points are for the live overlay."""
    side: str | None = None
    features: tuple[float, ...] = ()
    points: tuple[tuple[float, float], ...] = ()
    reason: str = ""
    multiple: bool = False


def _proportions(xyz):
    """Use 3D bone lengths to limit the effects of orientation and finger curl."""
    if len(xyz) != 21 or not all(math.isfinite(v) for point in xyz for v in point):
        return ()

    # Four wrist-to-knuckle distances, palm width and five joint-chain lengths.
    palm = [math.dist(xyz[0], xyz[i]) for i in (5, 9, 13, 17)]
    width = math.dist(xyz[5], xyz[17])
    fingers = [sum(math.dist(xyz[i], xyz[i+1]) for i in range(base, base+3))
               for base in (1, 5, 9, 13, 17)]
    scale = mean(palm)
    if scale <= 0:
        return ()
    features = tuple(length/scale for length in (*palm, width, *fingers))
    return features if all(.2 < v < 2.5 for v in features) else ()


def _observe(models, image):
    """Keep unusable detections out of both calibration and event matching."""
    palms = models.palms(image)
    if not palms:
        return Observation(reason="No hand in view.")
    if len(palms) > 1:
        return Observation(reason="Multiple hands in view.", multiple=True)
    pose = models.pose(image, palms[0])
    if pose is None:
        return Observation(reason="Hand position unclear.")
    points, world, right = pose
    if len(points) != 21 or not all(.01 < x < .99 and .01 < y < .99 for x, y in points):
        return Observation(reason="Keep the whole hand in view.")
    if not (0 <= right <= .2 or .8 <= right <= 1):
        return Observation(points=points, reason="Left or right unclear. Turn your hand slightly.")
    side = "right" if right > .5 else "left"

    # Check the hand region, so a sharp background cannot rescue a tiny hand.
    xs, ys = zip(*points)
    box = (int(min(xs)*image.width), int(min(ys)*image.height),
           int(max(xs)*image.width), int(max(ys)*image.height))
    crop = image.crop(box).convert("L")
    if min(crop.size) < 48:
        return Observation(side, points=points, reason="Move your hand closer.")
    edges = crop.filter(ImageFilter.FIND_EDGES).crop((1, 1, crop.width-1, crop.height-1))
    # Edge contrast favours sharp outlines even when the palm itself is smooth.
    if ImageStat.Stat(edges).stddev[0] < 6:
        return Observation(side, points=points, reason="Hold still or improve the lighting.")
    features = _proportions(world)
    if not features:
        return Observation(side, points=points, reason="Hand shape unclear.")
    return Observation(side, features, points, "Clear hand sample.")


class Detector:
    """Load the optional CPU models from disk only when explicitly requested."""
    def __init__(self, model_path):
        try:
            from .landmarks import HandModels
        except (ImportError, OSError) as exc:
            raise RuntimeError("Install the optional Grinch vision packages.") from exc
        self._models = HandModels(model_path)

    def detect(self, raw_jpeg: bytes) -> Observation:
        """Process one bounded JPEG in memory. Do not store the source image."""
        if not 0 < len(raw_jpeg) <= 6*1024*1024:
            return Observation(reason="Invalid camera frame.")
        try:
            with Image.open(io.BytesIO(raw_jpeg), formats=["JPEG"]) as source:
                if source.width*source.height > 16_000_000:
                    return Observation(reason="Camera frame too large.")
                image = source.convert("RGB")
        except (OSError, ValueError, Image.DecompressionBombError):
            return Observation(reason="Invalid camera frame.")
        return _observe(self._models, image)

    def close(self):
        """Release native model resources."""
        self._models = None


def _distance(a, b):
    """Root mean square fractional difference, weighting each ratio equally."""
    return math.sqrt(mean(((x-y)/y)**2 for x, y in zip(a, b)))


def compare(observations, profiles) -> str:
    """Require agreement across clear frames, with a gap for ambiguous scores."""
    clear = []
    for item in observations:
        if item.multiple:
            return "uncertain"
        if item.features:
            clear.append(item)
    if len(clear) < 2 or len({item.side for item in clear}) != 1:
        return "uncertain"
    side = clear[0].side
    baseline = profiles.get(side, [])
    if side not in ("left", "right") or len(baseline) < MIN_SAMPLES:
        return "uncertain"
    samples = [item.features for item in clear]
    for vector in (*baseline, *samples):
        if len(vector) != FEATURE_COUNT or not all(math.isfinite(v) and v > 0 for v in vector):
            return "uncertain"

    # Use three nearby examples rather than trusting a single atypical sample.
    # These are provisional shape tolerances, not probabilities of identity.
    scores = [median(sorted(_distance(sample, ref) for ref in baseline)[:3])
              for sample in samples]
    if max(scores) <= .04:
        return "match"
    if min(scores) >= .09 and all(_distance(sample, samples[0]) <= .05 for sample in samples):
        return "mismatch"
    return "uncertain"
