"""Synthetic landmark tests only. No camera, model download or network."""
import io
import unittest
from dataclasses import replace
from unittest.mock import Mock, patch

from PIL import Image, ImageDraw, ImageFilter

from textile.grinch.hands import (
    Detector, FEATURE_COUNT, MIN_SAMPLES, Observation, compare, _proportions,
)


def landmarks():
    """Build a synthetic wrist and five four-joint chains."""
    points = [[.5, .85, 0]]
    for finger in range(5):
        for joint in range(4):
            points.append([.2+.15*finger, .55-.12*joint, .02*joint])
    return points


def frame(size=220, sharp=True):
    """A striped test card provides high contrast without a photograph."""
    image = Image.new("RGB", (size, size), "gray")
    if sharp:
        draw = ImageDraw.Draw(image)
        for x in range(0, size, 8):
            draw.line((x, 0, x, size), fill="white")
    buf = io.BytesIO()
    image.save(buf, "JPEG")
    return buf.getvalue()


def synthetic_hand(np):
    """Draw tapered fingers and an elliptical palm entirely in memory."""
    y, x = np.mgrid[:480, :480]

    def stroke(u, v, a, b, radius):
        # Distance from a tapered line, negative inside its outline.
        dx, dy = a-u, b-v
        t = np.clip(((x-u)*dx+(y-v)*dy)/(dx*dx+dy*dy), 0, 1)
        return np.hypot(x-u-dx*t, y-v-dy*t)-radius*(1-.18*t)

    bones = [(235,304,235,510,64), (185,290,75,196,21), (174,215,142,77,19),
             (214,207,218,48,19), (252,210,276,63,18), (290,222,360,122,16),
             (183,280,194,302,43), (271,253,270,300,42), (200,217,268,222,37)]
    palm = np.hypot((x-234)*.93, (y-264)*.86)-76
    outline = np.minimum.reduce([stroke(*bone) for bone in bones]+[palm])
    # Add relief and two curved creases to the otherwise flat silhouette.
    shade = .44+.52*np.sqrt(1-np.clip(1+outline/20, 0, 1)**2)
    shade *= 1.17-x/850-y/960
    shade *= 1-.3*np.exp(-((np.hypot(x-133,y-295)-91)/2)**2)*((x>180)&(y>233)&(y<350))
    shade *= 1-.21*np.exp(-((np.hypot(x-234,y-500)-246)/2)**2)*((x>189)&(x<296))
    rgb = np.where((outline<0)[..., None], shade[..., None]*[228,160,120], [15,24,39])
    return Image.fromarray(rgb.astype("uint8"))


class DetectorTests(unittest.TestCase):
    def setUp(self):
        # Substitute only the optional native packages and their inference output.
        self.detector = Detector.__new__(Detector)
        self.models = self.detector._models = Mock()
        self.models.palms.return_value = [object()]
        self.points = [p[:2] for p in landmarks()]
        self.models.pose.return_value = (self.points, landmarks(), .03)

    def test_clear_sample_and_overlay(self):
        sample = self.detector.detect(frame())
        self.assertEqual(sample.side, "left")
        self.assertEqual(len(sample.features), FEATURE_COUNT)
        self.assertEqual(len(sample.points), 21)
        self.assertFalse(sample.multiple)
        self.detector.close()
        self.assertIsNone(self.detector._models)

    def test_bad_images_small_and_flat_regions(self):
        self.assertFalse(self.detector.detect(b"broken jpeg").features)
        self.models.palms.assert_not_called()
        self.assertFalse(self.detector.detect(frame(size=50)).features)
        self.assertFalse(self.detector.detect(frame(sharp=False)).features)

    def test_missing_obscured_and_multiple_hands(self):
        raw = frame()
        self.models.palms.return_value = []
        self.assertFalse(self.detector.detect(raw).features)
        self.models.palms.return_value = [object(), object()]
        self.assertTrue(self.detector.detect(raw).multiple)
        self.models.pose.assert_not_called()
        self.models.palms.return_value = [object()]
        self.points[2][0] = 1.02
        self.assertFalse(self.detector.detect(raw).features)
        self.points[2][0] = .2
        self.models.pose.return_value = (self.points, landmarks(), .5)
        self.assertFalse(self.detector.detect(raw).features)

    def test_geometry_ignores_position_rotation_and_scale(self):
        expected = _proportions(landmarks())
        points = [[3-2*y, 2*x-1, 2*z] for x, y, z in landmarks()]
        for actual, reference in zip(_proportions(points), expected, strict=True):
            self.assertAlmostEqual(actual, reference)
        points[7][0] = float("nan")
        self.assertFalse(_proportions(points))
        self.assertFalse(_proportions([points[0]]*21))


class LandmarkTests(unittest.TestCase):
    """Exercise optional OpenCV transforms with fixed network outputs."""
    @classmethod
    def setUpClass(cls):
        try:
            from textile.grinch import landmarks as vision
        except ModuleNotFoundError as exc:
            if exc.name in ("cv2", "numpy"):
                raise unittest.SkipTest("Optional Grinch vision packages are absent.") from exc
            raise
        cls.vision = vision

    def test_local_models_with_synthetic_hand(self):
        """Exercise both CPU networks when their verified weights are installed."""
        from textile.grinch import assets
        if not assets.installed():
            self.skipTest("Local Grinch models are absent.")
        detector = assets.load()
        self.addCleanup(detector.close)
        image = synthetic_hand(self.vision.np)

        def detect(source):
            buf = io.BytesIO()
            source.save(buf, "JPEG", quality=82)
            return detector.detect(buf.getvalue())

        upright, rotated = detect(image), detect(image.rotate(90))
        self.assertEqual(len(upright.features), FEATURE_COUNT)
        self.assertEqual(len(rotated.points), 21)
        profile = {upright.side: [upright.features]*MIN_SAMPLES}
        self.assertEqual(compare([upright, rotated], profile), "match")
        self.assertFalse(detect(image.filter(ImageFilter.GaussianBlur(4))).features)
        self.assertFalse(detect(Image.new("RGB", image.size)).features)

    def test_anchors_letterbox_and_duplicate_suppression(self):
        v = self.vision
        self.assertEqual(v.ANCHORS.shape, (2016, 2))
        self.assertEqual(v.ANCHORS[0].tolist(), [4, 4])
        self.assertEqual(v.ANCHORS[1152].tolist(), [8, 8])
        # The first two predictions describe one palm at the image centre.
        offsets = v.np.zeros((1, 2016, 18), dtype=v.np.float32)
        scores = v.np.zeros((1, 2016, 1))
        scores[0, :2] = 4
        offsets[0, :2, :4] = (92, 92, 20, 20)
        offsets[0, :2, 4:] = 92
        models = v.HandModels.__new__(v.HandModels)
        models.palm = Mock()
        with patch.object(v, "_run", return_value=(offsets, scores)):
            palms = models.palms(Image.new("RGB", (320, 240)))
        self.assertEqual(len(palms), 1)
        v.np.testing.assert_allclose(palms[0], [[160, 120]]*7)

    def test_sideways_palm_and_inverse_overlay(self):
        v = self.vision
        # A horizontal hand pointing right should point up in the pose crop.
        palm = v.np.array([[80, 120], [140, 95], [160, 120], [140, 145],
                           [120, 160], [100, 100], [110, 85]])
        transform = v._transform(palm)
        wrist, middle = palm[[0, 2]] @ transform[:, :2].T + transform[:, 2]
        self.assertAlmostEqual(wrist[0], middle[0])
        self.assertLess(middle[1], wrist[1])
        # Project a repeated wrist, then recover the original normalised point.
        pose = v.np.tile([*wrist, 0], (21, 1))
        models = v.HandModels.__new__(v.HandModels)
        models.hand = Mock()
        outputs = pose, v.np.array(.98), v.np.array(.97), v.np.array(landmarks())
        with patch.object(v, "_run", return_value=outputs):
            points, world, right = models.pose(Image.new("RGB", (320, 240)), palm)
        v.np.testing.assert_allclose(points, [(.25, .5)]*21)
        self.assertEqual(world, landmarks())
        self.assertAlmostEqual(right, .97)


class ComparisonTests(unittest.TestCase):
    def setUp(self):
        self.owner = Observation("left", _proportions(landmarks()))
        self.profiles = {"left": [self.owner.features]*MIN_SAMPLES}

    def longer_fingers(self, factor):
        """Change only the length of the five finger chains."""
        shape = self.owner.features
        return replace(self.owner, features=shape[:5]+tuple(x*factor for x in shape[5:]))

    def test_consensus_and_uncertainty_band(self):
        match = [self.owner, self.longer_fingers(1.02)]
        different = [self.longer_fingers(1.20), self.longer_fingers(1.21)]
        self.assertEqual(compare(match, self.profiles), "match")
        self.assertEqual(compare(different, self.profiles), "mismatch")
        self.assertEqual(compare([self.longer_fingers(1.09)]*2, self.profiles), "uncertain")
        self.assertEqual(compare(match+different, self.profiles), "uncertain")
        self.assertEqual(compare(different+[self.longer_fingers(.75)], self.profiles), "uncertain")

    def test_ambiguous_or_insufficient_evidence(self):
        right = replace(self.owner, side="right")
        for observations in ([], [self.owner], [self.owner, Observation()],
                             [self.owner, right], [right]*2,
                             [self.owner, self.owner, Observation(multiple=True)]):
            self.assertEqual(compare(observations, self.profiles), "uncertain")
        self.profiles["left"].pop()
        self.assertEqual(compare([self.owner]*2, self.profiles), "uncertain")

    def test_invalid_profile_and_single_bad_example(self):
        baseline = self.profiles["left"]
        baseline[0] = self.longer_fingers(1.20).features
        self.assertEqual(compare([self.longer_fingers(1.20)]*2, self.profiles), "mismatch")
        for invalid in ((), (float("nan"),)*FEATURE_COUNT, (0.,)*FEATURE_COUNT):
            baseline[0] = invalid
            self.assertEqual(compare([self.owner]*2, self.profiles), "uncertain")
