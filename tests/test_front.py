import io
import tempfile
import unittest
from uuid import uuid4

from fastapi.testclient import TestClient
from PIL import Image, ImageDraw
from textile.api import create_app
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
