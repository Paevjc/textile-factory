import io
import json
import httpx
import tempfile
import unittest
from uuid import uuid4

from fastapi.testclient import TestClient
from PIL import Image, ImageDraw
from textile.api import create_app
from textile.demo import proposal
from textile.models import Astra
from textile.schemas import now


def fixture(color=None, folded=False):
    image = Image.new("RGB", (240, 180), "white")
    if color:
        draw = ImageDraw.Draw(image)
        if folded:
            draw.rectangle((65, 70, 170, 130), fill=color)
        else:
            draw.rectangle((75, 30, 155, 150), fill=color)
            draw.rectangle((50, 30, 180, 65), fill=color)
    buf = io.BytesIO()
    image.save(buf, "PNG")
    return buf.getvalue()


class FrontPhoto(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.app = create_app(tmp.name)
        self.client = TestClient(self.app)
        self.addCleanup(self.client.close)
        self.w = self.app.state.wardrobe

    def enroll(self, color):
        return self.client.post("/api/garments", data={"area_id":"rail","category":"shirt"},
                                files={"photo":("front.png", fixture(color))})

    def test_preview_and_registration(self):
        r = self.client.post("/api/garments/preview", files={"photo":("front.png",fixture("red"))})
        self.assertEqual(r.status_code, 200)
        art = Image.open(io.BytesIO(r.content))
        self.assertLess(art.width, 200)
        self.assertEqual(art.getpixel((2,art.height-5))[3], 0)
        self.assertFalse(self.w.state()["garments"])
        self.assertEqual(self.enroll("red").status_code, 200)
        self.assertEqual(self.enroll("red").status_code, 400)
        g = self.w.state()["garments"][0]
        self.assertTrue(g["ref"].endswith(".jpg"))
        self.assertEqual(self.client.get("/"+g["art"]).content, r.content)
        self.assertEqual(self.enroll(None).status_code, 400)

    def test_five_synthetic_shirts_enroll_only_in_empty_catalog(self):
        r=self.client.post("/api/demo/test-shirts")
        self.assertEqual(r.status_code,200,r.text)
        garments=r.json()["garments"]
        self.assertEqual(len({g["ref"] for g in garments}),5)
        self.assertTrue(all(g["category"]=="shirt" and g["art"] for g in garments))
        self.assertEqual(self.client.get("/static/fixtures/shirts/plain-white.png").status_code,200)
        self.assertEqual(self.client.post("/api/demo/test-shirts").status_code,400)
        self.assertEqual(len(self.w.state()["garments"]),5)

    def test_no_location_needed_and_legacy_examples_still_match(self):
        red = self.enroll("red").json()["id"]
        result = self.client.post("/api/garments", data={"category":"shirt"},
                                  files={"photo":("front.png",fixture("blue"))})
        self.assertEqual(result.status_code,200,result.text)
        res = self.client.post("/api/captures",data={"capture_id":str(uuid4()),"source":"phone","captured_at":now()},
                               files=[("files",("before.png",fixture("red",True))),("files",("after.png",fixture()))])
        self.assertEqual(res.status_code,200,res.text)
        self.assertEqual(self.w.state()["reviews"][0]["proposal"]["candidates"][0],red)

    def test_auto_scene_tracks_mixed_storage_and_rejects_camera_move(self):
        def respond(request):
            self.assertIn("same_view",json.loads(request.content)["text"]["format"]["schema"]["properties"])
            return httpx.Response(200,json={"status":"completed","output":[{"type":"message","content":[
                {"type":"output_text","text":json.dumps({"same_view":False,"proposals":items})}]}]})
        items=[dict(proposal("add","shirt","red").model_dump(),storage="hanging",bbox=[0,0,300,300]),
               dict(proposal("add","shirt","blue").model_dump(),storage="folded",bbox=[500,500,1000,1000])]
        with httpx.Client(transport=httpx.MockTransport(respond)) as client:
            self.w.model=Astra(client)
            self.w.threshold=.95
            self.w.capture(str(uuid4()),"auto","camera",now(),[fixture("red")])
            gs=self.w.state()["garments"]
            self.assertEqual({g["scene_hint"] for g in gs},{"hanging · upper left","folded · lower right"})
            items=[dict(proposal("remove",g=gs[0]["id"],evidence="observed_removal").model_dump(),storage="unknown")]
            self.w.capture(str(uuid4()),"auto","camera",now(),[fixture("blue")])
            self.assertTrue(all(g["availability"]=="available" for g in self.w.state()["garments"]))
            self.assertEqual(self.w.state()["reviews"][0]["proposal"]["action"],"review")

    def test_changed_fold_requires_confirmation_and_learns_correction(self):
        red = self.enroll("red").json()["id"]
        blue = self.enroll("blue").json()["id"]
        def scan():
            self.w.capture(str(uuid4()),"rail","phone",now(),[fixture("red",True),fixture()])
            return self.w.state()["reviews"][0]
        r = scan()
        self.assertEqual(r["proposal"]["candidates"][0], red)
        self.assertTrue(all(g["availability"]=="available" for g in self.w.state()["garments"]))
        self.assertNotEqual(r["ref"], r["latest"])
        res = self.client.post("/api/reviews/"+r["id"],json={"action":"remove","learn":True,"garment_id":blue})
        self.assertEqual(res.status_code,200)
        garments = {g["id"]:g for g in self.w.state()["garments"]}
        self.assertEqual(garments[blue]["learned"],1)
        self.assertEqual(garments[blue]["availability"],"out")
        self.assertEqual(garments[red]["learned"],0)
        self.assertIn(blue,scan()["proposal"]["candidates"])
        self.assertFalse(self.w.state()["history"])

    def test_removal_test_ranks_and_does_not_modify_wardrobe(self):
        red = self.enroll("red").json()["id"]
        before = self.w.state()
        for final,expected in [(fixture(),[red]),(fixture("red",True),[])]:
            r=self.client.post("/api/removal-test",files=[("files",("before.png",fixture("red",True))),
                                                          ("files",("after.png",final))])
            self.assertEqual(r.status_code,200,r.text)
            self.assertEqual(r.json()["candidates"],expected)
        self.assertEqual(self.w.state(),before)
        with self.w.store.tx() as c:
            self.assertEqual(c.execute("SELECT count(*) FROM captures").fetchone()[0],0)

    def test_delete_excludes_garment_from_matching_but_preserves_history(self):
        red = self.enroll("red").json()["id"]
        res=self.client.post("/api/wear",json={"garment_ids":[red],"worn_at":now()})
        self.assertEqual(res.status_code,200,res.text)
        for _ in range(2):
            self.assertEqual(self.client.delete("/api/garments/"+red).status_code,200)
        state=self.w.state()
        self.assertEqual(state["garments"],[])
        self.assertEqual(state["archived_garments"][0]["id"],red)
        self.assertEqual(state["history"][0]["ids"],[red])
        r=self.client.post("/api/removal-test",files=[("files",("before.png",fixture("red",True))),
                                                      ("files",("after.png",fixture()))])
        self.assertEqual(r.json()["candidates"],[])
        self.assertEqual(self.enroll("red").status_code,200)
