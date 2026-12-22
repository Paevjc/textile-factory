"""Live sequence tests use synthetic images and mock transports, never real requests."""
import asyncio
import base64
import io
import json
import tempfile
import threading
import time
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
from textile.schemas import TrackingDecision, now
from textile.service import Wardrobe
from textile.tracking import SequenceDetector, LiveTracker, compare, thumbnail, valid_sequence, focus_views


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
        samples=[(BEFORE,0),(BEFORE,1),(DURING,1.25),(AFTER,1.5),(AFTER,2),(AFTER,3),(AFTER,3.5)]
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
                 (AFTER,4,0,2),(AFTER,0,0,3),(AFTER,-4,-4,3.5),(AFTER,4,4,4)]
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

    def test_stall_does_not_count_as_stable_time(self):
        d=SequenceDetector()
        for raw,t in [(BEFORE,0),(BEFORE,1),(AFTER,1.25),(AFTER,4),(AFTER,5)]:
            self.assertIsNone(d.sample(frame(raw,t)))
        self.assertEqual([f.image for f in d.sample(frame(AFTER,6))],[BEFORE,AFTER])

    def test_fast_changes_roll_forward_once_in_both_directions(self):
        # A quick pickup may occur entirely between two camera samples.
        d=SequenceDetector()
        sequence=[BEFORE]*6+[AFTER]*14+[BEFORE]*14
        events=[event for i,raw in enumerate(sequence) if (event:=d.sample(frame(raw,i*.25)))]
        self.assertEqual([[f.image for f in e] for e in events],[[BEFORE,AFTER],[AFTER,BEFORE]])
        self.assertTrue(d.metrics["baseline_ready"])
        self.assertEqual(d.baseline[0].received,1.0)
        self.assertGreater(d.scene[0].received,d.baseline[0].received)
        self.assertTrue(valid_sequence([BEFORE,AFTER]))
        self.assertFalse(valid_sequence([BEFORE,BEFORE]))

    def test_focus_is_local_aligned_and_not_a_removal_decision(self):
        before,after=focus_views(BEFORE,shifted(AFTER,8,4))
        self.assertEqual(before.size,after.size)
        self.assertLess(before.width,200)
        self.assertLess(before.height,240)
        # The changed patch contains the bright garment before and not after.
        self.assertGreater(before.getpixel((before.width//2,before.height//2))[0],180)
        self.assertLess(after.getpixel((after.width//2,after.height//2))[0],160)
        self.assertIsNone(focus_views(BEFORE,shifted(BEFORE,8,4)))

    def test_handheld_edges_do_not_move_locked_baseline(self):
        """Half-thumbnail-pixel shifts across fabric edges must not trigger a paid event."""
        with Image.open(io.BytesIO(BEFORE)) as image:
            draw=ImageDraw.Draw(image)
            for x in range(25,245,13):
                draw.rectangle((x,50,x+5,195),fill="#292929")
            buf=io.BytesIO();image.save(buf,"JPEG")
        original=buf.getvalue()
        d=SequenceDetector()
        for i in range(6): d.sample(frame(original,i*.25))
        locked=d.baseline
        self.assertIsNotNone(locked)
        for i,(dx,dy) in enumerate([(2,2),(12,0),(-6,6),(0,0)]):
            displaced=shifted(original,dx,dy)
            for j in range(12):
                self.assertIsNone(d.sample(frame(displaced,1.5+3*i+.25*j)))
                self.assertIs(d.baseline,locked)
        self.assertIs(d.scene,locked)

    def test_obstruction_holds_lock_until_original_view_returns(self):
        """A covered lens and a new view must not become the new wardrobe."""
        d=SequenceDetector()
        for i in range(6): d.sample(frame(BEFORE,i*.25))
        locked=d.baseline
        dark=io.BytesIO()
        Image.new("RGB",(320,240),"black").save(dark,"JPEG")
        for i,raw in enumerate([dark.getvalue()]+[AFTER]*13):
            self.assertIsNone(d.sample(frame(raw,1.5+i*.25)))
            self.assertIs(d.baseline,locked)
        self.assertTrue(d.realign)
        self.assertIsNone(d.sample(frame(BEFORE,5.25)))
        self.assertFalse(d.realign)
        self.assertIs(d.baseline,locked)

    def test_small_persistent_deviation_and_transient_browsing(self):
        # A small folded item may occupy less than the previous 5% trigger area.
        with Image.open(io.BytesIO(AFTER)) as image:
            ImageDraw.Draw(image).rectangle((45,65,77,123),fill="#dddddd")
            buf=io.BytesIO();image.save(buf,"JPEG")
        small=buf.getvalue()
        delta=compare(thumbnail(small),thumbnail(AFTER)).changed
        self.assertTrue(.025<=delta<.05)
        d=SequenceDetector()
        sequence=[small]*6+[AFTER]*4+[small]*12+[AFTER]*12
        events=[event for i,raw in enumerate(sequence) if (event:=d.sample(frame(raw,i*.25)))]
        self.assertEqual([[f.image for f in e] for e in events],[[small,AFTER]])

    def test_obscured_view_and_uniform_brightness_do_not_trigger(self):
        # Losing the view breaks continuity. A new baseline needs fresh samples.
        with Image.open(io.BytesIO(BEFORE)) as image:
            light=io.BytesIO();image.point(lambda v:min(v+30,255)).save(light,"JPEG")
            dark=io.BytesIO();Image.new("RGB",image.size,"black").save(dark,"JPEG")
        d=SequenceDetector()
        sequence=[BEFORE]*6+[light.getvalue()]*11+[dark.getvalue()]+[AFTER]*14
        for i,raw in enumerate(sequence):
            self.assertIsNone(d.sample(frame(raw,i*.25)))


class TrackingTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.model=Mock()
        self.w=Wardrobe(self.tmp.name,self.model)
        self.g=self.w.enroll(BEFORE,"shirt","White","auto",0)
        self.model.compare_wardrobe.return_value=TrackingDecision(same_view=True,action="remove",evidence="leaving_in_motion",
            garment_id=self.g,identity_confidence=.99,change_confidence=.99,reason="Observed movement")

    def capture(self,id=None,at=None,frames=None):
        return self.w.track_change(id or str(uuid4()),"auto",at or now(),frames or [BEFORE,DURING,AFTER])

    def test_removal_idempotent_manual_restore(self):
        event=str(uuid4());at=now()
        self.assertEqual(self.capture(event,at)["status"],"removed")
        self.assertEqual(self.w.state()["garments"][0]["availability"],"out")
        self.assertEqual(self.capture(event,at)["status"],"removed")
        self.model.compare_wardrobe.assert_called_once()
        self.assertFalse(self.w.state()["history"])
        self.assertFalse(self.w.state()["reviews"])
        self.w.set_availability(self.g,True)
        self.assertEqual(self.w.state()["garments"][0]["availability"],"available")
        self.assertEqual(self.capture(event,at)["status"],"removed")
        self.assertEqual(self.w.state()["garments"][0]["availability"],"available")

    def test_invalid_evidence_never_charges(self):
        self.assertEqual(self.capture(frames=[BEFORE,BEFORE])["status"],"unchanged")
        self.assertEqual(self.capture(frames=[BEFORE,shifted(BEFORE,4,4)])["status"],"unchanged")
        self.assertEqual(self.capture(frames=[BEFORE,BEFORE,AFTER])["status"],"unchanged")
        self.assertEqual(self.capture(frames=[BEFORE,shifted(BEFORE,8,4),shifted(BEFORE,-8,-4)])["status"],"unchanged")
        self.model.compare_wardrobe.assert_not_called()
        self.assertEqual(self.w.state()["garments"][0]["availability"],"available")

    def test_pair_with_positive_evidence_then_return_when_all_out(self):
        # A garment held outside the rail is stronger evidence than an empty gap.
        decision=self.model.compare_wardrobe.return_value
        self.model.compare_wardrobe.return_value=decision.model_copy(update={"evidence":"carried_out_in_final"})
        self.assertEqual(self.capture(frames=[BEFORE,DURING])["status"],"removed")
        self.model.compare_wardrobe.return_value=decision.model_copy(update={"action":"return","evidence":"stored_in_final"})
        event=str(uuid4());at=now()
        for _ in range(2):
            self.assertEqual(self.capture(event,at,[AFTER,BEFORE])["status"],"returned")
        self.assertEqual(self.model.compare_wardrobe.call_count,2)
        state=self.w.state()
        self.assertEqual(state["garments"][0]["availability"],"available")
        self.assertEqual(state["garments"][0]["area_id"],"auto")
        self.assertEqual(state["history"],[])
        with self.w.store.tx() as c:
            self.assertEqual(c.execute("SELECT count(*) FROM events WHERE capture_id=?",(event,)).fetchone()[0],1)

    def test_motion_claim_on_pair_and_low_confidence_need_confirmation(self):
        # No movement photograph exists. A confident assertion cannot supply it.
        event=str(uuid4())
        self.assertEqual(self.capture(event,frames=[BEFORE,AFTER])["status"],"review")
        state=self.w.state()
        self.assertEqual(state["garments"][0]["availability"],"available")
        self.assertEqual(state["tracking_reviews"][0]["candidates"],[self.g])
        w=Wardrobe(self.tmp.name,self.model)
        self.assertEqual(w.state()["tracking_reviews"][0]["event_id"],event)
        self.assertEqual(w.resolve_tracking(event,"remove",self.g)["status"],"removed")
        with self.assertRaises(ValueError): w.resolve_tracking(event,"remove",self.g)
        self.assertFalse(w.state()["tracking_reviews"])
        self.model.compare_wardrobe.return_value=TrackingDecision(same_view=True,action="return",
            evidence="stored_in_final",garment_id=self.g,identity_confidence=.65,change_confidence=.65,reason="Similar shirts")
        event=str(uuid4())
        self.assertEqual(self.capture(event,frames=[AFTER,BEFORE])["status"],"review")
        self.assertEqual(w.state()["garments"][0]["availability"],"out")
        self.assertEqual(w.resolve_tracking(event,"return",self.g)["status"],"returned")
        self.assertFalse(w.state()["history"])

    def test_stale_confirmation_and_malformed_model_result(self):
        # Manual changes invalidate the outstanding suggestion, including after a restart.
        event=str(uuid4())
        self.assertEqual(self.capture(event,frames=[BEFORE,AFTER])["status"],"review")
        self.w.set_availability(self.g,True)
        self.assertFalse(self.w.state()["tracking_reviews"])
        with self.assertRaises(ValueError): self.w.resolve_tracking(event,"remove",self.g)
        self.model.compare_wardrobe.return_value=dict(self.model.compare_wardrobe.return_value.model_dump(),same_view="true")
        self.assertEqual(self.capture()["status"],"failed")
        self.assertEqual(self.w.state()["garments"][0]["availability"],"available")

    def test_manual_correction_during_settling_or_analysis_wins(self):
        cutoff=now()
        self.w.set_availability(self.g,True)
        change=self.w.track_change(str(uuid4()),"auto",now(),[BEFORE,DURING,AFTER],changed_at=cutoff)
        self.assertEqual(change["status"],"unchanged")
        self.model.compare_wardrobe.assert_not_called()
        def correct(*args,**kwargs):
            self.w.set_availability(self.g,True)
            return self.model.compare_wardrobe.return_value
        self.model.compare_wardrobe.side_effect=correct
        self.assertEqual(self.capture()["status"],"unchanged")
        self.assertEqual(self.w.state()["garments"][0]["availability"],"available")

    def test_review_api_restricts_origin_candidates_and_direction(self):
        # Resolve against the original choice set, never an ID enrolled afterwards.
        event=str(uuid4())
        self.capture(event,frames=[BEFORE,AFTER])
        extra=self.w.enroll(DURING,"shirt","Grey","auto",0)
        route=f"/api/live-camera/tracking/reviews/{event}"
        with TestClient(create_app(self.tmp.name),base_url="http://127.0.0.1:8000",client=("127.0.0.1",1234)) as client:
            payload={"action":"remove","garment_id":self.g}
            self.assertEqual(client.post(route,json=payload,headers={"Origin":"https://untrusted.invalid"}).status_code,403)
            self.assertEqual(client.post(route,json=dict(payload,garment_id=extra)).status_code,400)
            self.assertEqual(client.post(route,json=dict(payload,action="return")).status_code,400)
            self.assertEqual(client.post(route,json={"action":"dismiss"}).status_code,200)
            self.assertFalse(client.get("/api/state").json()["tracking_reviews"])
        self.assertEqual(self.w.state()["garments"][0]["availability"],"available")

    def test_uncertain_unknown_reframed_and_stale_no_change(self):
        for changes,reason in (({"same_view":False},"align"),({"action":"unchanged","garment_id":None,"evidence":"none"},"no lasting"),
                               ({"garment_id":"invented"},"valid catalog")):
            decision=TrackingDecision(same_view=True,action="remove",evidence="leaving_in_motion",garment_id=self.g,identity_confidence=.99,change_confidence=.99,reason="Test")
            self.model.compare_wardrobe.return_value=decision.model_copy(update=changes)
            result=self.capture()
            self.assertEqual(result["status"],"unchanged")
            self.assertIn(reason,result["reason"])
        self.assertEqual(self.capture(at=(datetime.now(timezone.utc)-timedelta(days=1)).isoformat())["status"],"unchanged")
        self.assertEqual(self.w.state()["garments"][0]["availability"],"available")

    def test_one_detected_change_has_specific_review_reason(self):
        """Separate missing identity, missing evidence and below-threshold identity."""
        self.w.track_threshold=.90
        decision=self.model.compare_wardrobe.return_value
        for changes,reason in (({"garment_id":None},"one garment"),({"evidence":"none"},"leaving storage"),
                               ({"identity_confidence":.85},"90%"),({"change_confidence":.85},"90%"),({"action":"review"},"could not verify")):
            self.model.compare_wardrobe.return_value=decision.model_copy(update=changes)
            result=self.capture()
            self.assertEqual(result["status"],"review")
            self.assertIn(reason,result["reason"])
            self.assertEqual(result["confidence"],min(changes.get("identity_confidence",.99),changes.get("change_confidence",.99))
                             if result["garment_id"] is not None else 0.0)
        self.assertEqual(self.w.state()["garments"][0]["availability"],"available")

    def test_uncertain_direction_retains_identity_and_reason_on_pair(self):
        """A plausible two-frame match is actionable without silently mutating inventory."""
        decision=self.model.compare_wardrobe.return_value
        for action in ("review","unchanged"):
            self.model.compare_wardrobe.return_value=decision.model_copy(update={
                "action":action,"evidence":"ambiguous","identity_confidence":.96,
                "change_confidence":.4,"reason":"Matching collar; departure not visible"})
            result=self.capture(frames=[BEFORE,AFTER])
            self.assertEqual(result["status"],"review")
            self.assertEqual(result["garment_id"],self.g)
            self.assertEqual(result["identity_confidence"],.96)
            self.assertEqual(result["change_confidence"],.4)
            self.assertEqual(result["confidence"],.4)
            self.assertEqual(result["model_reason"],"Matching collar; departure not visible")
        state=self.w.state()
        self.assertEqual(state["garments"][0]["availability"],"available")
        self.assertEqual(len(state["tracking_reviews"]),2)
        event=state["tracking_reviews"][0]["event_id"]
        self.assertEqual(self.w.resolve_tracking(event,"remove",self.g)["status"],"removed")
        self.assertFalse(self.w.state()["tracking_reviews"])

    def test_alternate_reference_is_explicit_local_bounded_and_not_a_duplicate_garment(self):
        route=f"/api/garments/{self.g}/tracking-reference"
        with TestClient(create_app(self.tmp.name),base_url="http://127.0.0.1:8000",client=("127.0.0.1",1234)) as client:
            files={"photo":("alternate.jpg",DURING,"image/jpeg")}
            self.assertEqual(client.post(route,files=files,headers={"Origin":"https://untrusted.invalid"}).status_code,403)
            self.assertEqual(client.post(route,files=files).status_code,200)
            self.assertEqual(client.post(route,files=files).status_code,400)
            garments=client.get("/api/state").json()["garments"]
            self.assertEqual(len(garments),1)
            self.assertEqual(garments[0]["learned"],1)
            self.assertEqual(garments[0]["availability"],"available")
        # One model call still contains the original and the alternate for the same ID.
        self.capture()
        candidates=self.model.compare_wardrobe.call_args.args[1]
        self.assertEqual([g["id"] for g in candidates],[self.g])
        self.assertIn("alternate_ref",candidates[0])
        self.assertNotEqual(candidates[0]["ref"],candidates[0]["alternate_ref"])

    def test_local_order_never_excludes_and_caps_alternates(self):
        # Explicit alternate views with distinct bytes; colour is only a ranking hint.
        others=[]
        for i in range(4):
            gid=self.w.enroll(scene(40+i*10),"shirt",str(i),"auto",0)
            self.w.add_tracking_reference(gid,scene(100+i*10))
            others.append(gid)
        self.w.add_tracking_reference(self.g,DURING)
        self.model.compare_wardrobe.return_value=self.model.compare_wardrobe.return_value.model_copy(
            update={"action":"review","garment_id":None,"identity_confidence":0,"evidence":"ambiguous"})
        result=self.capture()
        packet=self.model.compare_wardrobe.call_args.args[1]
        self.assertCountEqual([g["id"] for g in packet],[self.g,*others])
        self.assertEqual(sum("alternate_ref" in g for g in packet),3)
        self.assertEqual(result["candidates"],[g["id"] for g in packet])
        self.assertEqual(self.w.state()["tracking_reviews"][0]["candidates"],result["candidates"])

    def test_confidence_is_session_scoped_and_cannot_replace_evidence(self):
        """An explicit score applies only to a supported known garment in this session."""
        self.w.track_threshold=.95
        decision=self.model.compare_wardrobe.return_value
        self.model.compare_wardrobe.return_value=decision.model_copy(update={"identity_confidence":.86,"change_confidence":.89})
        def run(frames,cutoff):
            return self.w.track_change(str(uuid4()),"auto",now(),frames,confidence=cutoff)
        self.assertEqual(run([BEFORE,AFTER],.80)["status"],"review")
        self.assertEqual(run([BEFORE,DURING,AFTER],.90)["status"],"review")
        self.assertEqual(run([BEFORE,DURING,AFTER],.85)["status"],"removed")
        self.assertEqual(self.w.track_threshold,.95)

    def test_retake_is_explicit_local_and_makes_no_model_request(self):
        """A retake starts one new baseline, preserving the session and catalog."""
        self.model.model=MODEL
        app=create_app(self.tmp.name,model=self.model)
        tracker=app.state.live_tracker
        camera=app.state.live_camera
        camera.active={"stop":False}
        camera.area_id="auto"
        camera.preview_frame=lambda:frame(BEFORE,time.monotonic())
        route="/api/live-camera/tracking"
        with TestClient(app,base_url="http://127.0.0.1:8000",client=("127.0.0.1",1234)) as client:
            self.assertEqual(client.post(route+"/baseline").status_code,400)
            self.assertEqual(client.post(route+"/start",json={"confidence":.2}).status_code,400)
            started=client.post(route+"/start",json={"confidence":.85}).json()
            self.assertEqual(started["confidence"],.85)
            for _ in range(40):
                if client.get(route).json()["motion"]["baseline_ready"]: break
                time.sleep(.06)
            self.assertTrue(tracker.status()["motion"]["baseline_ready"])
            old=tracker.detector
            self.assertEqual(client.post(route+"/baseline",headers={"Origin":"https://untrusted.invalid"}).status_code,403)
            fresh=client.post(route+"/baseline").json()
            self.assertTrue(fresh["enabled"])
            self.assertEqual(fresh["confidence"],.85)
            self.assertFalse(fresh["motion"]["baseline_ready"])
            self.assertIsNot(tracker.detector,old)
            client.post(route+"/stop")
        self.model.compare_wardrobe.assert_not_called()
        self.assertEqual(self.w.state()["garments"][0]["availability"],"available")

    def test_repeated_action_does_not_offer_the_reverse_change(self):
        """A repeated removal can never create a suggested return."""
        self.assertEqual(self.capture()["status"],"removed")
        self.assertIn("already marked unavailable",self.capture()["reason"])
        self.assertFalse(self.w.state()["tracking_reviews"])
        self.assertEqual(self.w.state()["garments"][0]["availability"],"out")

    def test_unidentified_removal_confirmed_in_wardrobe_updates_scan_and_database(self):
        """Run the actual tracking loop with two synthetic garments and a mock vision reply."""
        other=self.w.enroll(DURING,"shirt","Blue","auto",0)
        self.model.model=MODEL
        self.model.compare_wardrobe.return_value=TrackingDecision(same_view=True,action="review",
            evidence="ambiguous",garment_id=None,identity_confidence=0,change_confidence=.54,reason="Similar sleeves")
        app=create_app(self.tmp.name,model=self.model)
        camera=app.state.live_camera
        camera.active={"stop":False}
        camera.area_id="auto"
        # The first frame validates the connection. The rest establish a baseline and a settled change.
        samples=iter(frame(image,i*.5) for i,image in enumerate([BEFORE]*4+[AFTER]*5))
        last=frame(AFTER,4)
        camera.preview_frame=lambda:next(samples,last)
        route="/api/live-camera/tracking"
        with TestClient(app,base_url="http://127.0.0.1:8000",client=("127.0.0.1",1234)) as client, \
                patch("textile.tracking.SAMPLE_SECONDS",.005):
            self.assertEqual(client.post(route+"/start",json={"model":MODEL}).status_code,200)
            for _ in range(150):
                status=client.get(route).json()
                if status["result"]: break
                time.sleep(.02)
            client.post(route+"/stop")
            self.assertEqual(status["result"]["status"],"review")
            pending=client.get("/api/state").json()["tracking_reviews"][0]
            self.assertCountEqual(pending["candidates"],[self.g,other])
            choice={"action":"remove","garment_id":self.g}
            confirmed=client.post(route+"/reviews/"+pending["event_id"],json=choice)
            self.assertEqual(confirmed.json()["status"],"removed")
            self.assertEqual(client.get(route).json()["result"],confirmed.json())
            self.assertEqual(client.post(route+"/reviews/"+pending["event_id"],json=choice).status_code,400)
        # A brand-new DB connection sees exactly one removal and no wear records.
        state=Wardrobe(self.tmp.name).state()
        self.assertEqual({g["id"]:g["availability"] for g in state["garments"]},{self.g:"out",other:"available"})
        self.assertFalse(state["tracking_reviews"] or state["history"])
        self.model.compare_wardrobe.assert_called_once()

    def test_hourly_budget_and_failed_attempts_persist(self):
        self.w.track_limit=1
        self.model.compare_wardrobe.side_effect=RuntimeError("mock failure")
        self.assertEqual(self.capture()["status"],"failed")
        self.w=Wardrobe(self.tmp.name,self.model);self.w.track_limit=1
        self.assertEqual(self.capture()["status"],"limit")
        self.model.compare_wardrobe.assert_called_once()
        self.assertEqual(self.w.state()["garments"][0]["availability"],"available")

    def test_compact_real_adapter_request(self):
        seen=[]
        def response(req):
            body=json.loads(req.content);seen.append(body)
            decision=TrackingDecision(same_view=True,action="remove",evidence="leaving_in_motion",garment_id=self.g,identity_confidence=.99,change_confidence=.99,reason="Observed")
            return httpx.Response(200,json={"status":"completed","output":[{"type":"message","content":[{"type":"output_text","text":decision.model_dump_json()}]}]})
        with patch.dict("os.environ",{"TEXTILE_MODEL":"gpt-6-luna"}),httpx.Client(transport=httpx.MockTransport(response)) as transport:
            self.w.model=Astra(transport)
            self.assertEqual(self.capture()["status"],"removed")
        self.assertEqual(len(seen),1);body=seen[0]
        self.assertEqual(body["model"],"gpt-6-luna")
        self.assertEqual(body["reasoning"]["effort"],"low")
        self.assertFalse(body["store"]);self.assertEqual(body["max_output_tokens"],1200)
        images=[i for i in body["input"][0]["content"] if i["type"]=="input_image"]
        self.assertEqual(len(images),5)
        self.assertIn("Aligned changed-region close-ups",str(body["input"][0]["content"]))
        schema=body["text"]["format"]["schema"]
        self.assertIn("identity_confidence",schema["required"])
        self.assertIn("change_confidence",schema["required"])
        for image in images:
            self.assertLessEqual(max(Image.open(io.BytesIO(base64.b64decode(image["image_url"].split(",")[1]))).size),640)

    def test_sol_and_astra_share_pair_contract_without_global_mutation(self):
        """Check exact frame labels and per-session routing on a mock HTTP transport."""
        seen=[]
        def response(req):
            seen.append(json.loads(req.content))
            result=TrackingDecision(same_view=True,action="review",evidence="ambiguous",
                                    garment_id=None,identity_confidence=0,change_confidence=.4,reason="Two similar garments")
            part={"type":"output_text","text":result.model_dump_json()}
            return httpx.Response(200,json={"status":"completed","output":[{"type":"message","content":[part]}]})
        self.assertEqual(MODEL,"gpt-6.2-sol")
        with patch.dict("os.environ",{"TEXTILE_MODEL":MODEL}),httpx.Client(transport=httpx.MockTransport(response)) as client:
            self.w.model=Astra(client)
            for model in (None,"gpt-6.3-astra",None):
                result=self.w.track_change(str(uuid4()),"auto",now(),[BEFORE,AFTER],model=model)
                self.assertEqual(result["status"],"review")
        self.assertEqual([r["model"] for r in seen],[MODEL,"gpt-6.3-astra",MODEL])
        for request in seen:
            parts=request["input"][0]["content"]
            allowed=request["text"]["format"]["schema"]["properties"]["garment_id"]["anyOf"]
            self.assertEqual(allowed,[{"type":"string","enum":[self.g]},{"type":"null"}])
            self.assertEqual([parts[1]["text"],parts[3]["text"]],["Baseline","Settled final"])
            self.assertEqual(sum(p["type"]=="input_image" for p in parts),4)
            self.assertTrue(request["text"]["format"]["strict"])
            self.assertFalse(request["store"])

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
    async def test_next_change_waits_for_slow_request_or_is_discarded_on_stop(self):
        """A second change during analysis is bounded and cannot spend after disarming."""
        for stop_early in (False,True):
            camera=Mock();camera.active={};camera.area_id="auto"
            raw=[BEFORE]*4+[AFTER]*5+[BEFORE]*5
            samples=[frame(image,i*.5) for i,image in enumerate(raw)]
            source=iter(samples)
            camera.preview_frame.side_effect=lambda:next(source,samples[-1])
            release=threading.Event()
            def slow(*args,**kwargs):
                release.wait(5)
                return {"status":"unchanged","reason":"Test","garment_id":None}
            w=Mock();w.model.model=MODEL;w.track_change.side_effect=slow
            tracker=LiveTracker(camera,w)
            with patch("textile.tracking.SAMPLE_SECONDS",.001):
                with self.assertRaises(ValueError): tracker.start("unknown-model")
                self.assertEqual(tracker.start("gpt-6.3-astra")["model"],"gpt-6.3-astra")
                try:
                    for _ in range(250):
                        if tracker.detector.scene and tracker.detector.scene[0] is samples[-1]: break
                        await asyncio.sleep(.01)
                    self.assertIs(tracker.detector.scene[0],samples[-1])
                    self.assertIs(tracker.detector.baseline[0],samples[3])
                    self.assertEqual(w.track_change.call_count,1)
                    if stop_early: tracker.stop()
                    release.set()
                    if not stop_early:
                        for _ in range(100):
                            if w.track_change.call_count==2: break
                            await asyncio.sleep(.01)
                        self.assertEqual(w.track_change.call_args.args[3],(AFTER,BEFORE))
                        self.assertEqual(w.track_change.call_args.kwargs["model"],"gpt-6.3-astra")
                finally:
                    release.set();tracker.stop()
                    await asyncio.wait_for(tracker.task,2)
                self.assertEqual(w.track_change.call_count,1 if stop_early else 2)

    async def test_runs_one_batch_and_stops_when_preview_ends(self):
        camera=Mock();camera.active={};camera.area_id="auto"
        samples=iter([frame(BEFORE,0),frame(BEFORE,0),frame(BEFORE,1),frame(DURING,1.25),
                      frame(AFTER,1.5),frame(AFTER,2.5),frame(AFTER,3.5)])
        latest=frame(AFTER,3.5)
        camera.preview_frame.side_effect=lambda:next(samples,latest)
        w=Mock();w.track_change.return_value={"status":"removed","reason":"Removed","garment_id":"test"}
        tracker=LiveTracker(camera,w)
        with patch("textile.tracking.SAMPLE_SECONDS",.001):
            tracker.start()
            for _ in range(100):
                if tracker.result:break
                await asyncio.sleep(.01)
            self.assertEqual(tracker.result["status"],"removed")
            self.assertEqual(tracker.frames,(BEFORE,DURING,AFTER))
            w.track_change.assert_called_once()
            camera.active=None
            await asyncio.wait_for(tracker.task,1)
            self.assertFalse(tracker.enabled)
