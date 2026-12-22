"""Offline Grinch integration with synthetic frames, decisions and local transports."""
import asyncio
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import Mock, patch
from uuid import uuid4

import httpx
from fastapi.testclient import TestClient

from textile.api import create_app
from textile.camera import Frame
from textile.grinch.capture import MAX_VIEWS, ReachDetector, select_views
from textile.grinch.hands import FEATURE_COUNT, MIN_SAMPLES, Observation
from textile.grinch.profile import Profile
from textile.models import MODEL
from textile.schemas import TrackingDecision, now
from test_tracking import BEFORE, DURING, AFTER, frame, scene

BASE = "/api/grinch/"
REACH = scene(170)


def baseline():
    """Small variations around a scripted profile, without biometric data."""
    return {side: [(1+i*.001,)*FEATURE_COUNT for i in range(MIN_SAMPLES)]
            for side in ("left", "right")}


class ReachTests(unittest.TestCase):
    def test_side_buffer_does_not_change_inventory_evidence(self):
        detector = ReachDetector()
        # First browse and return. The fast reach falls between two ordinary polls.
        for i, image in enumerate([BEFORE]*5+[DURING, BEFORE]):
            self.assertIsNone(detector.sample(frame(image, i*.25)))
        detector.remember(frame(REACH, 1.625))
        for i in range(9):
            sequence = detector.sample(frame(AFTER, 1.75+i*.25))
        self.assertEqual([f.image for f in sequence], [BEFORE, AFTER])
        self.assertEqual(detector.take(), (REACH, AFTER))
        self.assertFalse(detector.take())

    def test_feed_stall_discards_old_hands_and_limits_work(self):
        detector = ReachDetector()
        for i, image in enumerate([BEFORE]*5+[DURING, REACH]):
            detector.sample(frame(image, i*.25))
        for i in range(9):
            sequence = detector.sample(frame(AFTER, 5+i*.25))
        self.assertTrue(sequence)
        self.assertEqual(detector.take(), (AFTER,))
        self.assertEqual(len(select_views([bytes([i]) for i in range(90)])), MAX_VIEWS)
        self.assertEqual(select_views([DURING]*5), (DURING,))


class CameraFeed(httpx.AsyncByteStream):
    """One synthetic MJPEG frame followed by an open connection until cancelled."""
    closed = False

    async def __aiter__(self):
        yield (b"--test\r\nContent-Type: image/jpeg\r\nContent-Length: "
               + str(len(BEFORE)).encode() + b"\r\n\r\n" + BEFORE + b"\r\n")
        await asyncio.Event().wait()

    async def aclose(self):
        self.closed = True


class GrinchTests(unittest.TestCase):
    def setUp(self):
        # All writes, including the owner profile, live under the test directory.
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.file = self.root / "private" / "profile.json"
        self.enterContext(patch("textile.grinch.profile.profile_path", return_value=self.file))
        self.enterContext(patch("textile.tracking.SAMPLE_SECONDS", .005))
        self.push = self.enterContext(patch("textile.grinch.notify.notify", return_value=True))
        self.enterContext(patch("textile.grinch.notify.configured", return_value=True))
        self.provider = Mock(model=MODEL)
        self.feed = CameraFeed()

        def camera(req):
            self.assertEqual(req.url.path, "/stream")
            return httpx.Response(200, stream=self.feed, headers={
                "content-type": "multipart/x-mixed-replace; boundary=test"})

        self.app = create_app(self.root, self.provider, camera_transport=httpx.MockTransport(camera))
        self.client = self.enterContext(TestClient(self.app, base_url="http://127.0.0.1:8000",
                                                   client=("127.0.0.1", 1234)))
        self.tracker = self.app.state.live_tracker
        self.camera = self.tracker.camera
        self.camera.ip = "192.168.0.200"
        self.camera.active = {"stop": False}
        self.camera.area_id = "auto"
        self.camera.latest = Frame(BEFORE, now(), time.monotonic())
        self.vision = self.tracker.vision = Mock()
        self.vision.detect.return_value = Observation("left", (1.20,)*FEATURE_COUNT)
        self.w = self.app.state.wardrobe
        self.gid = self.w.enroll(BEFORE, "shirt", "White", "auto", 0)
        self.provider.compare_wardrobe.return_value = TrackingDecision(
            action="remove", same_view=True, evidence="leaving_in_motion",
            garment_id=self.gid, confidence=.99, reason="Scripted removal")

    def tearDown(self):
        self.client.post(BASE+"stop")
        self.wait(lambda: not self.tracker.task or self.tracker.task.done())

    def wait(self, condition):
        """Wait for the tracker loop without depending on one exact scheduling delay."""
        deadline = time.monotonic()+4
        while not condition():
            if time.monotonic() > deadline:
                self.fail("Timed out: "+self.tracker.message)
            time.sleep(.005)

    def post(self, action, **payload):
        response = self.client.post(BASE+action, json=payload)
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def status(self):
        return self.client.get(BASE+"status").json()

    def arm(self, **options):
        self.tracker.profile.save(baseline(), {})
        self.post("arm", consent=True, model=MODEL, **options)
        self.assertTrue(self.status()["armed"])

    def reach(self, wait_for_check=True):
        """Drive actual sampling, garment policy, local comparison and publication."""
        t = time.monotonic()+.5
        for i, image in enumerate([BEFORE]*5+[DURING, REACH]+[AFTER]*9):
            sample = Frame(image, now(), t+i*.25)
            self.camera.latest = sample
            self.wait(lambda: self.tracker.detector.previous == sample.received)
        if wait_for_check:
            self.wait(lambda: self.tracker.profile.checks)
        else:
            self.wait(lambda: self.provider.compare_wardrobe.called)
        return self.tracker.event_id

    def test_local_only_consent_and_plain_tracking(self):
        for path in ("status", "sample", "arm", "feedback", "stop", "reset"):
            response = self.client.request("GET" if path=="status" else "POST", BASE+path,
                                           headers={"Origin": "https://untrusted.invalid"})
            self.assertEqual(response.status_code, 403)
        self.assertEqual(self.client.post(BASE+"arm", json={"consent": True}).status_code, 400)
        self.tracker.profile.save(baseline(), {})
        for payload in ({"consent": False}, {"consent": "false"}, {}, {"consent": True, "model": "bad"}):
            self.assertIn(self.client.post(BASE+"arm", json=payload).status_code, (400, 422))
        self.assertFalse(self.status()["armed"])
        self.client.post("/api/live-camera/tracking/start", json={"model": MODEL}).raise_for_status()
        self.assertFalse(self.status()["armed"])
        self.assertFalse(self.post("leave")["enabled"])
        self.vision.detect.assert_not_called()
        self.push.assert_not_called()

    def test_offline_enrollment_is_single_use_private_and_resettable(self):
        self.w.model = None
        result = self.client.post(BASE+"sample")
        self.assertEqual(result.headers["cache-control"], "no-store")
        self.assertNotIn("features", result.text)
        token = result.json()["token"]
        self.assertTrue(token)
        self.assertEqual(self.post("enroll", token=token)["counts"]["left"], 1)
        self.assertEqual(self.client.post(BASE+"enroll", json={"token": token}).status_code, 400)
        for payload in ({"token":str(uuid4())}, {"token": token, "features": [1]}):
            self.assertGreaterEqual(self.client.post(BASE+"enroll", json=payload).status_code, 400)
        second = self.post("sample")
        self.camera.active = {"stop":False}
        self.assertEqual(self.client.post(BASE+"enroll", json={"token":second["token"]}).status_code, 400)
        self.assertEqual(len(Profile(self.root).hands["left"]), 1)
        self.assertNotIn("jpeg", self.file.read_text())
        self.assertNotIn("192.168", self.file.read_text())
        self.post("reset")
        self.assertFalse(self.file.exists())
        self.tracker.profile.save(baseline(), {})
        self.assertEqual(self.client.post(BASE+"arm", json={"consent": True}).status_code, 400)
        self.provider.compare_wardrobe.assert_not_called()

    def test_one_alert_for_removal_and_only_explicit_learning(self):
        self.arm(phone=True)
        key = self.reach()
        self.wait(lambda: self.push.called)
        events = self.status()["events"]
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]["verdict"], "mismatch")
        self.assertEqual(events[0]["garment"], "White shirt")
        self.assertTrue(events[0]["can_learn"])
        self.assertFalse(Profile(self.root).events()[0]["can_learn"])
        self.assertEqual(self.status()["counts"]["left"], MIN_SAMPLES)
        self.provider.compare_wardrobe.assert_called_once()
        self.assertEqual(len(self.provider.compare_wardrobe.call_args.args[0]), 3)
        self.assertEqual(self.w.state()["garments"][0]["availability"], "out")
        self.assertFalse(self.w.state()["history"])
        self.assertEqual(self.post("feedback", id=key, choice="mine")["counts"]["left"], MIN_SAMPLES+1)
        self.assertEqual(self.client.post(BASE+"feedback", json={"id":key,"choice":"mine"}).status_code, 400)
        self.push.assert_called_once_with()
        self.assertFalse(self.post("leave")["enabled"])

    def test_local_profile_check_never_changes_inventory_or_calls_cloud(self):
        self.w.model = None
        self.tracker.profile.save(baseline(), {})
        def observe(raw):
            self.camera.latest = Frame(REACH, now(), time.monotonic())
            return Observation("right", (1.15,)*FEATURE_COUNT)
        self.vision.detect.side_effect = observe
        self.assertIn("Outside", self.post("sample")["reason"])
        self.assertEqual(self.status()["counts"]["right"], MIN_SAMPLES)
        self.assertFalse(self.status()["events"])
        self.provider.compare_wardrobe.assert_not_called()
        self.push.assert_not_called()

    def test_owner_match_stays_quiet(self):
        self.vision.detect.return_value = Observation("left", (1.01,)*FEATURE_COUNT)
        self.arm(phone=True)
        self.reach()
        self.wait(lambda: self.tracker.profile.events())
        self.assertEqual(self.status()["events"][0]["verdict"], "match")
        self.assertEqual(self.status()["counts"]["left"], MIN_SAMPLES)
        self.push.assert_not_called()

    def test_confirmed_return_ignores_a_different_hand(self):
        self.w.set_availability(self.gid, False)
        self.provider.compare_wardrobe.return_value = TrackingDecision(
            action="return", same_view=True, evidence="stored_in_final",
            garment_id=self.gid, confidence=.99, reason="Scripted return")
        self.arm(phone=True)
        self.reach(wait_for_check=False)
        self.wait(lambda: self.tracker.result)
        self.assertEqual(self.tracker.result["status"], "returned")
        self.assertFalse(self.status()["events"])
        self.push.assert_not_called()

    def test_detector_error_is_uncertain_and_cannot_train(self):
        self.vision.detect.side_effect = RuntimeError("bad input")
        self.arm(phone=True)
        key = self.reach()
        self.wait(lambda: self.tracker.profile.events())
        result = self.post("feedback", id=key, choice="mine")
        self.assertEqual(result["events"][0]["verdict"], "uncertain")
        self.assertEqual(result["counts"]["left"], MIN_SAMPLES)
        self.push.assert_not_called()

    def test_manual_confirmation_releases_pending_check(self):
        self.provider.compare_wardrobe.return_value = TrackingDecision(
            action="review", same_view=True, evidence="ambiguous",
            garment_id=None, confidence=.4, reason="Uncertain garment")
        self.arm()
        key = self.reach()
        self.post("leave")
        self.assertFalse(self.status()["events"])
        self.assertEqual(self.w.state()["garments"][0]["availability"], "available")
        self.client.post("/api/live-camera/tracking/reviews/"+key,
                         json={"garment_id": self.gid, "action":"remove"}).raise_for_status()
        event = self.status()["events"][0]
        self.assertEqual((event["id"],event["verdict"]), (key,"mismatch"))
        self.assertEqual(self.post("feedback", id=key, choice="other")["counts"]["left"], MIN_SAMPLES)
        self.push.assert_not_called()

    def test_background_survives_navigation_and_closes_one_stream(self):
        self.camera.active = self.camera.latest = None
        self.arm(background=True)
        self.assertTrue(self.post("leave")["background"])
        self.assertTrue(self.status()["armed"])
        for endpoint in ("stop","disconnect","tracking/stop"):
            response = self.client.post("/api/live-camera/"+endpoint, headers={"Origin":"https://untrusted.invalid"})
            self.assertEqual(response.status_code, 403)
        self.assertEqual(self.client.post(BASE+"reset").status_code, 400)
        self.post("stop")
        self.wait(lambda: self.tracker.task.done())
        self.assertTrue(self.feed.closed)
        self.assertIsNone(self.camera.active)
        self.assertFalse(self.status()["armed"])
        self.provider.compare_wardrobe.assert_not_called()

    def test_stop_releases_background_camera_before_slow_cloud_finishes(self):
        self.camera.active = self.camera.latest = None
        release = threading.Event()
        decision = self.provider.compare_wardrobe.return_value
        def slow(*args, **kwargs):
            release.wait(8)
            return decision
        self.provider.compare_wardrobe.side_effect = slow
        self.arm(background=True, phone=True)
        try:
            self.reach(wait_for_check=False)
            self.post("stop")
            self.wait(lambda: self.feed.closed and self.tracker.reader.done())
            self.assertIsNone(self.camera.active)
            self.assertFalse(self.status()["armed"])
            self.assertFalse(self.tracker.task.done())
        finally:
            release.set()
        self.wait(lambda: self.tracker.task.done())
        self.push.assert_not_called()

    def test_dismissed_review_never_becomes_a_grinch_alert(self):
        self.provider.compare_wardrobe.return_value = TrackingDecision(
            action="review", same_view=True, evidence="ambiguous",
            garment_id=None, confidence=.4, reason="Uncertain change")
        self.arm(phone=True)
        key = self.reach()
        self.client.post("/api/live-camera/tracking/reviews/"+key,
                         json={"action":"dismiss"}).raise_for_status()
        self.assertNotIn(key, self.tracker.profile.checks)
        self.assertFalse(self.status()["events"])
        self.push.assert_not_called()
