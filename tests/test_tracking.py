"""Live sequence tests use synthetic images and mock transports, never real requests."""
import asyncio
import base64
import io
import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import Mock, patch
from uuid import uuid4

import httpx
from fastapi.testclient import TestClient
from PIL import Image, ImageDraw, ImageChops
from textile.api import create_app
from textile.camera import Frame
from textile.models import Astra, MODEL
from textile.schemas import RemovalDecision, now
from textile.service import Wardrobe
from textile.tracking import SequenceDetector, LiveTracker, compare, thumbnail, valid_sequence


def scene(position):
    im=Image.new("RGB",(320,240),"#777777")
    draw=ImageDraw.Draw(im)
    draw.rectangle((0,0,320,30),fill="#c0c0c0")
    draw.rectangle((245,70,305,190),fill="#333333")
    if position is not None:
        draw.rectangle((position,65,position+60,180),fill="#dddddd")
    stream=io.BytesIO();im.save(stream,"JPEG");return stream.getvalue()

BEFORE,DURING,AFTER=scene(30),scene(140),scene(None)

def frame(raw,t):
    return Frame(raw,now(),t)


def shifted(raw,dx,dy):
    """Synthetic translations in 320x240 source pixels, not actual wardrobe imagery."""
    with Image.open(io.BytesIO(raw)) as original:
        image=ImageChops.offset(original,dx,dy)
        stream=io.BytesIO();image.save(stream,"JPEG");return stream.getvalue()


class DetectorTests(unittest.TestCase):
    def test_stationary_transient_and_valid(self):
        d=SequenceDetector()
        for i in range(50):
            self.assertIsNone(d.sample(frame(BEFORE,i*.25)))
        d.sample(frame(DURING,13))
        for i in range(12):
            self.assertIsNone(d.sample(frame(BEFORE,13.25+i*.25)))
        self.assertTrue(valid_sequence([BEFORE,DURING,AFTER]))
        self.assertFalse(valid_sequence([BEFORE,BEFORE,AFTER]))
        self.assertFalse(valid_sequence([BEFORE,DURING,BEFORE]))
        d.reset()
        samples=[(BEFORE,0),(BEFORE,1),(DURING,1.25),(AFTER,1.5),(AFTER,2),(AFTER,3.5)]
        events=[v for raw,t in samples if (v:=d.sample(frame(raw,t)))]
        self.assertEqual(len(events),1)
        self.assertEqual([f.image for f in events[0]],[BEFORE,DURING,AFTER])

    def test_handshake_baseline_and_no_false_events(self):
        d=SequenceDetector()
        offsets=[(0,0),(8,4),(-8,-4),(4,-8),(-4,8)]
        for i in range(60):
            dx,dy=offsets[i%len(offsets)]
            self.assertIsNone(d.sample(frame(shifted(BEFORE,dx,dy),i*.25)))
            if i==5:
                self.assertTrue(d.metrics["baseline_ready"])
        self.assertTrue(d.metrics["baseline_ready"])
        # Camera movement alone must also fail the service-level evidence gate.
        self.assertFalse(valid_sequence([shifted(BEFORE,0,0),shifted(BEFORE,8,4),shifted(BEFORE,-8,-4)]))
        pair=compare(thumbnail(BEFORE),thumbnail(shifted(BEFORE,8,4)))
        self.assertLess(pair.changed,pair.raw_changed)
        self.assertEqual((pair.dx,pair.dy),(2,1))

    def test_removal_with_camera_jitter(self):
        d=SequenceDetector()
        samples=[(BEFORE,0,0,0),(BEFORE,4,4,.5),(BEFORE,-4,4,1),
                 (DURING,8,0,1.25),(AFTER,-4,0,1.5),
                 (AFTER,4,0,2),(AFTER,-4,-4,3.5),(AFTER,4,4,4)]
        events=[]
        for raw,dx,dy,t in samples:
            result=d.sample(frame(shifted(raw,dx,dy),t))
            if result: events.append(result)
        self.assertEqual(len(events),1)
        self.assertTrue(valid_sequence([f.image for f in events[0]]))

    def test_reframe_alone_does_not_trigger(self):
        d=SequenceDetector()
        for raw,t in [(BEFORE,0),(BEFORE,1),(shifted(BEFORE,40,20),1.25),
                      (shifted(BEFORE,40,20),2),(shifted(BEFORE,40,20),4),
                      (shifted(BEFORE,40,20),5)]:
            self.assertIsNone(d.sample(frame(raw,t)))

    def test_missing_middle_does_not_trigger(self):
        d=SequenceDetector()
        for raw,t in [(BEFORE,0),(BEFORE,1),(AFTER,1.25),(AFTER,4),(AFTER,5)]:
            self.assertIsNone(d.sample(frame(raw,t)))


class TrackingTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.model=Mock()
        self.w=Wardrobe(self.tmp.name,self.model)
        self.g=self.w.enroll(BEFORE,"shirt","White","auto",0)
        self.model.detect_removal.return_value=RemovalDecision(same_view=True,observed_removal=True,
            garment_id=self.g,confidence=.99,reason="Observed movement")

    def capture(self,id=None,at=None,frames=None):
        return self.w.track_removal(id or str(uuid4()),"auto",at or now(),frames or [BEFORE,DURING,AFTER])

    def test_removal_idempotent_manual_restore(self):
        event=str(uuid4());at=now()
        self.assertEqual(self.capture(event,at)["status"],"removed")
        self.assertEqual(self.w.state()["garments"][0]["availability"],"out")
        self.assertEqual(self.capture(event,at)["status"],"removed")
        self.model.detect_removal.assert_called_once()
        self.assertFalse(self.w.state()["history"])
        self.assertFalse(self.w.state()["reviews"])
        self.w.set_availability(self.g,True)
        self.assertEqual(self.w.state()["garments"][0]["availability"],"available")
        self.assertEqual(self.capture(event,at)["status"],"removed")
        self.assertEqual(self.w.state()["garments"][0]["availability"],"available")

    def test_invalid_evidence_never_charges(self):
        self.assertEqual(self.capture(frames=[BEFORE,BEFORE,AFTER])["status"],"unchanged")
        self.assertEqual(self.capture(frames=[BEFORE,shifted(BEFORE,8,4),shifted(BEFORE,-8,-4)])["status"],"unchanged")
        self.model.detect_removal.assert_not_called()
        self.assertEqual(self.w.state()["garments"][0]["availability"],"available")

    def test_uncertain_unknown_reframed_and_stale_no_change(self):
        for changes in ({"confidence":.5},{"same_view":False},{"observed_removal":False},{"garment_id":"invented"}):
            decision=RemovalDecision(same_view=True,observed_removal=True,garment_id=self.g,confidence=.99,reason="Test")
            self.model.detect_removal.return_value=decision.model_copy(update=changes)
            self.assertEqual(self.capture()["status"],"unchanged")
        self.assertEqual(self.capture(at=(datetime.now(timezone.utc)-timedelta(days=1)).isoformat())["status"],"unchanged")
        self.assertEqual(self.w.state()["garments"][0]["availability"],"available")

    def test_hourly_budget_and_failed_attempts_persist(self):
        self.w.track_limit=1
        self.model.detect_removal.side_effect=RuntimeError("mock failure")
        self.assertEqual(self.capture()["status"],"failed")
        self.w=Wardrobe(self.tmp.name,self.model);self.w.track_limit=1
        self.assertEqual(self.capture()["status"],"limit")
        self.model.detect_removal.assert_called_once()
        self.assertEqual(self.w.state()["garments"][0]["availability"],"available")

    def test_compact_real_adapter_request(self):
        seen=[]
        def response(req):
            body=json.loads(req.content);seen.append(body)
            decision=RemovalDecision(same_view=True,observed_removal=True,garment_id=self.g,confidence=.99,reason="Observed")
            return httpx.Response(200,json={"status":"completed","output":[{"type":"message","content":[{"type":"output_text","text":decision.model_dump_json()}]}]})
        with patch.dict("os.environ",{"TEXTILE_MODEL":"gpt-6-luna"}),httpx.Client(transport=httpx.MockTransport(response)) as transport:
            self.w.model=Astra(transport)
            self.assertEqual(self.capture()["status"],"removed")
        self.assertEqual(len(seen),1);body=seen[0]
        self.assertEqual(body["model"],"gpt-6-luna")
        self.assertEqual(body["reasoning"]["effort"],"low")
        self.assertFalse(body["store"]);self.assertEqual(body["max_output_tokens"],1200)
        images=[i for i in body["input"][0]["content"] if i["type"]=="input_image"]
        self.assertEqual(len(images),4)
        for image in images:
            self.assertLessEqual(max(Image.open(io.BytesIO(base64.b64decode(image["image_url"].split(",")[1]))).size),640)

    def test_import_and_availability_api(self):
        with tempfile.TemporaryDirectory() as root:
            with TestClient(create_app(root),base_url="http://127.0.0.1:8000",client=("127.0.0.1",1234)) as client:
                result=client.post("/api/garments/import-references")
                self.assertEqual(result.status_code,200,result.text)
                garments=result.json()["garments"];self.assertEqual(len(garments),5)
                gid=garments[0]["id"]
                self.assertEqual(client.post("/api/garments/import-references").status_code,400)
                self.assertEqual(client.post(f"/api/garments/{gid}/availability",data={"available":"false"}).status_code,200)
                self.assertEqual(next(g for g in client.get("/api/state").json()["garments"] if g["id"]==gid)["availability"],"out")
                self.assertEqual(client.post(f"/api/garments/{gid}/availability",data={"available":"true"}).status_code,200)
                self.assertEqual(client.post("/api/live-camera/tracking/start",headers={"Origin":"https://untrusted.invalid"}).status_code,403)


class TrackerLoopTests(unittest.IsolatedAsyncioTestCase):
    async def test_runs_one_batch_and_stops_when_preview_ends(self):
        camera=Mock();camera.active={};camera.area_id="auto"
        samples=iter([frame(BEFORE,0),frame(BEFORE,0),frame(BEFORE,1),frame(DURING,1.25),
                      frame(AFTER,1.5),frame(AFTER,3.5)])
        latest=frame(AFTER,3.5)
        camera.preview_frame.side_effect=lambda:next(samples,latest)
        w=Mock();w.track_removal.return_value={"status":"removed","reason":"Removed","garment_id":"test"}
        tracker=LiveTracker(camera,w)
        with patch("textile.tracking.SAMPLE_SECONDS",.001):
            tracker.start()
            for _ in range(100):
                if tracker.result:break
                await asyncio.sleep(.01)
            self.assertEqual(tracker.result["status"],"removed")
            self.assertEqual(tracker.frames,(BEFORE,DURING,AFTER))
            w.track_removal.assert_called_once()
            camera.active=None
            await asyncio.wait_for(tracker.task,1)
            self.assertFalse(tracker.enabled)
