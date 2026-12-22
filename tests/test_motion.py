"""Synthetic camera events only. No physical device, private image or network needed."""
import base64
import json
import os
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import Mock, patch
from uuid import uuid4

import httpx
from fastapi.testclient import TestClient
from textile.api import create_app
from textile.demo import drawing, proposal
from textile.models import Astra
from textile.motion import MAX_JPEG
from textile.service import jpeg

BEFORE = drawing("shirt", "blue")
MOVING = drawing("shirt", "orange")
AFTER = drawing("shirt", "green")
LOCAL = "http://127.0.0.1:8000"


def local_client(app):
    return TestClient(app, base_url=LOCAL, client=("127.0.0.1", 50000))


def observation(action, frame, **kwargs):
    """Supply a scripted, zero-based evidence index just like the model adapter."""
    item = proposal(action, **kwargs)
    item.frame = frame
    return item


class MotionEvents(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.app = create_app(self.tmp.name, threshold=0.95)
        self.client = local_client(self.app)
        self.addCleanup(self.client.close)
        self.w = self.app.state.wardrobe
        self.shelf = self.client.post("/api/areas", json={
            "name": "Folded shirts", "kind": "shelf", "visible": True
        }).json()["id"]
        self.rail = self.enable("rail")

    def enable(self, area):
        response = self.client.post(f"/api/motion/{area}/enable", headers={"Origin": LOCAL})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers["cache-control"], "no-store")
        self.assertEqual(response.json()["path"], f"/api/camera/{area}/events")
        return response.json()["token"]

    def send(self, frames=(BEFORE, AFTER), *, area="rail", token=None, event=None, age=0):
        """Use the device's multipart contract and repeat the files field in order."""
        return self.client.post(f"/api/camera/{area}/events", headers={
            "X-Camera-Token": self.rail if token is None else token,
            "X-Capture-Id": event or str(uuid4()), "X-Event-Age-Ms": str(age)
        }, files=[("files", (f"{i}.jpg", data, "image/jpeg")) for i, data in enumerate(frames)])

    def status(self):
        result = self.client.get("/api/motion")
        self.assertTrue(result.json()["can_manage"])
        self.assertNotIn(self.rail, result.text)
        return {row["area_id"]: row for row in result.json()["areas"]}

    def test_local_opt_in_only_and_restart_revocation(self):
        self.assertEqual(set(self.status()), {"auto", "rail", self.shelf})
        self.assertFalse(self.status()[self.shelf]["enabled"])
        for area in ("drawer", "missing"):
            self.assertEqual(self.client.post(f"/api/motion/{area}/enable").status_code, 400)
        self.assertEqual(self.client.post("/api/motion/rail/enable").status_code, 409)
        disable = "/api/motion/rail/disable"
        for headers in ({"Origin": "https://example.org"}, {"Host": "example.org"},
                        {"Sec-Fetch-Site": "cross-site"}):
            self.assertEqual(self.client.post(disable, headers=headers).status_code, 403)
        with TestClient(self.app, base_url=LOCAL) as remote:
            self.assertFalse(remote.get("/api/motion").json()["can_manage"])
            self.assertEqual(remote.post(disable).status_code, 403)
        self.assertEqual(self.send(area=self.shelf).status_code, 403)
        self.assertEqual(self.send(token="").status_code, 403)
        self.assertEqual(self.client.post(disable).status_code, 200)
        self.assertEqual(self.send().status_code, 403)
        self.assertNotEqual(self.enable("rail"), self.rail)
        self.assertEqual(self.send().status_code, 403)
        with local_client(create_app(self.tmp.name)) as fresh:
            self.assertFalse(any(a["enabled"] for a in fresh.get("/api/motion").json()["areas"]))
        self.assertEqual(list((self.w.store.root / "images").iterdir()), [])

    def test_invalid_batches_never_reach_analysis(self):
        self.w.model = Mock()
        for frames in [(AFTER,), (BEFORE, AFTER) * 2, (b"not jpeg", AFTER),
                       (b"\xff\xd8broken", AFTER), (BEFORE, AFTER + bytes(MAX_JPEG))]:
            self.assertIn(self.send(frames).status_code, (400, 413, 415))
        for age in (-1, 86400001):
            self.assertEqual(self.send(age=age).status_code, 422)
        self.assertEqual(self.send(event="garbage").status_code, 422)
        self.assertEqual(self.client.post("/api/captures", data={
            "capture_id": str(uuid4()), "source": "motion", "area_id": "rail",
            "captured_at": datetime.now(timezone.utc).isoformat()
        }, files={"files": ("x.jpg", AFTER, "image/jpeg")}).status_code, 400)
        self.w.model.analyze.assert_not_called()
        self.assertEqual(self.status()["rail"]["event_count"], 0)

    def test_camera_lan_isolates_dashboard_and_old_unpaired_uploads(self):
        # Allow only paired device events from another host, even with a forged Host.
        with patch.dict(os.environ, TEXTILE_CAMERA_LAN="1"):
            app = create_app(self.tmp.name)
        with local_client(app) as operator, TestClient(app, base_url=LOCAL) as device:
            self.assertFalse(operator.get("/api/motion").json()["lan_required"])
            setup = operator.post("/api/motion/rail/enable").json()
            for url in ("/", "/api/state", "/api/motion", "/images/private.jpg"):
                self.assertEqual(device.get(url).status_code, 403)
            for url in ("/api/camera/rail", "/api/captures", "/api/motion/rail/enable"):
                self.assertEqual(device.post(url).status_code, 403)
            headers = {"X-Capture-Id": str(uuid4()), "X-Event-Age-Ms": "0", "X-Camera-Token": setup["token"]}
            files = [("files", ("sample.jpg", image, "image/jpeg")) for image in (BEFORE, AFTER)]
            self.assertEqual(device.post(setup["path"], headers=headers, files=files).status_code, 200)
            self.assertEqual(operator.get("/api/motion/notifications").json(), {"reviews": 1, "selections": 0})

    def test_offline_review_separates_areas_and_keeps_latest_rescan(self):
        shelf = self.enable(self.shelf)
        self.assertEqual(self.send().status_code, 200)
        self.assertEqual(self.send(area=self.shelf, token=shelf).status_code, 200)
        newest = self.send().json()["id"]
        reviews = {r["area_id"]: r for r in self.client.get("/api/state").json()["reviews"]}
        self.assertEqual(set(reviews), {"rail", self.shelf})
        rail = reviews["rail"]
        self.assertEqual(rail["capture_id"], newest)
        self.assertEqual(rail["latest"], rail["motion_frames"][-1])
        self.assertEqual(len(rail["motion_frames"]), 2)
        self.assertEqual(self.status()["rail"]["event_count"], 2)
        self.assertEqual(self.status()[self.shelf]["event_count"], 1)
        self.assertEqual(self.client.post("/api/reviews/" + rail["id"],
            json={"action": "add", "category": "shirt", "color": "green"}).status_code, 200)
        self.assertEqual(len(self.w.state()["garments"]), 1)

    def test_ordered_model_input_and_idempotent_delivery(self):
        # A phone scan in this area must never replace the fixed device's baseline.
        self.w.capture(str(uuid4()), "rail", "phone", datetime.now(timezone.utc).isoformat(),
                       [drawing("shirt", "black")], fixture=[])
        requests = []

        def respond(request):
            requests.append(json.loads(request.content)["input"][0]["content"])
            item = observation("add", 2, category="shirt", color="green")
            return httpx.Response(200, json={"status": "completed", "output": [{
                "type": "message", "content": [{"type": "output_text",
                "text": json.dumps({"same_view": True, "proposals": [
                    dict(item.model_dump(), storage="hanging")]})}]}]})

        frames = (BEFORE, MOVING, AFTER)
        event = str(uuid4())
        with httpx.Client(transport=httpx.MockTransport(respond)) as transport:
            self.w.model = Astra(transport)
            self.assertFalse(self.send(frames, event=event).json()["duplicate"])
            self.assertTrue(self.send(frames, event=event, age=5000).json()["duplicate"])
            self.assertEqual(self.send(frames[::-1], event=event).status_code, 400)
            self.assertEqual(self.send(frames, event=event, area=self.shelf,
                                       token=self.enable(self.shelf)).status_code, 400)
        self.assertEqual(len(requests), 1)
        self.assertIn("Frame 0 is the baseline", requests[0][0]["text"])
        images = [base64.b64decode(part["image_url"].split(",")[1])
                  for part in requests[0] if part["type"] == "input_image"]
        self.assertEqual(images, [jpeg(frame) for frame in frames])
        self.assertEqual(self.status()["rail"]["last_frame_count"], 3)
        self.assertEqual(self.status()["rail"]["event_count"], 1)
        self.assertEqual(len(self.w.state()["garments"]), 1)
        self.assertEqual(self.w.state()["garments"][0]["scene_hint"], "hanging · middle centre")

    def test_moved_camera_cannot_automatically_remove_from_a_mixed_view(self):
        """The paired camera supplies its own baseline and rejects a reframed removal."""
        token = self.enable("auto")
        garment = self.client.post("/api/garments", data={"category": "shirt"},
            files={"photo": ("front.jpg", BEFORE, "image/jpeg")}).json()["id"]
        self.w.capture(str(uuid4()), "auto", "phone", datetime.now(timezone.utc).isoformat(),
                       [AFTER], fixture=[])
        item = observation("remove", 1, g=garment, evidence="observed_removal")
        scene = {"same_view": False, "proposals": [dict(item.model_dump(), storage="folded")]}
        self.w.model = Astra(Mock())
        self.w.model._request = Mock(return_value=scene)
        response = self.send((BEFORE, MOVING, AFTER), area="auto", token=token)
        self.assertEqual(response.status_code, 200)
        content, schema, _ = self.w.model._request.call_args.args
        self.assertIn("same_view", schema["properties"])
        self.assertFalse(any(part.get("text", "").startswith("Prior area") for part in content))
        state = self.w.state()
        self.assertEqual(state["garments"][0]["availability"], "available")
        self.assertEqual(state["reviews"][0]["proposal"]["action"], "review")
        self.assertEqual(state["suggestions"], [])
        self.assertEqual(state["history"], [])

    def test_one_front_photo_matches_a_folded_camera_view_only_after_confirmation(self):
        """Keep the team's example-based matching and the camera's ordered evidence."""
        import io
        from PIL import Image, ImageDraw

        # A folded rectangle and a front-facing shirt share a colour, not a silhouette.
        view = Image.new("RGB", (360, 360), "white")
        empty, folded = io.BytesIO(), io.BytesIO()
        view.save(empty, "JPEG")
        ImageDraw.Draw(view).rectangle((45, 100, 320, 210), fill="blue")
        view.save(folded, "JPEG")
        response = self.client.post("/api/garments", data={"area_id": self.shelf, "category": "shirt"},
                                    files={"photo": ("front.jpg", BEFORE, "image/jpeg")})
        self.assertEqual(response.status_code, 200)
        garment = response.json()["id"]
        delivery = self.send((folded.getvalue(), MOVING, empty.getvalue()),
                             area=self.shelf, token=self.enable(self.shelf))
        self.assertEqual(delivery.status_code, 200)
        state = self.w.state()
        review = state["reviews"][0]
        self.assertEqual(review["proposal"]["candidates"], [garment])
        self.assertEqual(review["latest"], review["motion_frames"][2])
        self.assertEqual(state["garments"][0]["availability"], "available")
        self.assertEqual(state["garments"][0]["learned"], 0)
        confirm = self.client.post("/api/reviews/" + review["id"], json={
            "action": "remove", "learn": True, "garment_id": garment})
        self.assertEqual(confirm.status_code, 200)
        state = self.w.state()
        self.assertEqual(state["garments"][0]["availability"], "out")
        self.assertEqual(state["garments"][0]["learned"], 1)
        self.assertEqual(state["history"], [])

    def test_failed_analysis_retries_with_original_event_time(self):
        event = str(uuid4())
        self.w.model = Mock()
        self.w.model.analyze.side_effect = [ValueError("private model detail"), []]
        before = datetime.now(timezone.utc)
        failed = self.send(event=event, age=5000)
        self.assertEqual(failed.status_code, 502)
        self.assertNotIn("private model detail", failed.text)
        row = self.status()["rail"]
        self.assertEqual(row["last_status"], "failed")
        self.assertGreaterEqual(datetime.fromisoformat(row["last_event_at"]), before - timedelta(seconds=5))
        self.assertLess(datetime.fromisoformat(row["last_event_at"]), before)
        self.assertEqual(self.send(event=event, age=10000).status_code, 200)
        current = self.status()["rail"]
        self.assertEqual(current["last_event_at"], row["last_event_at"])
        self.assertEqual(current["last_status"], "processed")
        self.assertEqual(current["event_count"], 1)

    def test_only_observed_movement_can_remove_and_late_rail_cannot_undo_shelf(self):
        shelf = self.enable(self.shelf)
        self.w.model = Mock()
        self.w.model.analyze.return_value = [observation("add", 1, category="shirt", color="green")]
        self.assertEqual(self.send().status_code, 200)
        garment = self.w.state()["garments"][0]["id"]
        remove = observation("remove", 1, g=garment, evidence="observed_removal")
        self.w.model.analyze.return_value = [remove]
        self.assertEqual(self.send().status_code, 200)
        self.assertEqual(self.w.state()["garments"][0]["availability"], "available")
        self.assertTrue(self.w.state()["reviews"])
        self.assertEqual(self.send((AFTER, MOVING, BEFORE)).status_code, 200)
        self.assertEqual(self.w.state()["garments"][0]["availability"], "out")
        self.w.model.analyze.return_value = [observation("present", 1, g=garment, evidence="visible_in_storage")]
        self.assertEqual(self.send(area=self.shelf, token=shelf).status_code, 200)
        self.assertEqual(self.send(age=30000).status_code, 200)
        state = self.w.state()
        self.assertEqual(state["garments"][0]["area_id"], self.shelf)
        self.assertEqual(state["garments"][0]["availability"], "available")
        self.assertEqual(state["history"], [])

    def test_old_or_low_confidence_frames_cannot_enroll(self):
        self.w.model = Mock()
        item = observation("add", 0, category="shirt", color="blue")
        self.w.model.analyze.return_value = [item]
        self.assertEqual(self.send().status_code, 200)
        item.frame, item.confidence = 1, 0.7
        self.assertEqual(self.send().status_code, 200)
        self.w.threshold = None
        item.confidence = 1
        self.assertEqual(self.send().status_code, 200)
        self.assertEqual(self.w.state()["garments"], [])
        self.assertEqual(len(self.w.state()["reviews"]), 2)

    def test_delayed_shelf_evidence_leaves_newer_rail_review_open(self):
        shelf = self.enable(self.shelf)
        self.w.model = Mock()
        self.w.model.analyze.return_value = [observation("add", 1, category="shirt", color="green")]
        self.assertEqual(self.send(age=60000).status_code, 200)
        garment = self.w.state()["garments"][0]["id"]
        self.w.model.analyze.return_value = [observation("review", 1, g=garment, evidence="partial")]
        self.assertEqual(self.send().status_code, 200)
        self.w.model.analyze.return_value = [observation("present", 1, g=garment, evidence="visible_in_storage")]
        self.assertEqual(self.send(area=self.shelf, token=shelf, age=30000).status_code, 200)
        self.assertEqual(self.w.state()["reviews"][0]["area_id"], "rail")


if __name__ == "__main__":
    unittest.main()
