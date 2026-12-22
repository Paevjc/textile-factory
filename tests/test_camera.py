import json
import tempfile
import time
import unittest
from uuid import uuid4

import httpx
from fastapi.testclient import TestClient

from textile.api import create_app
from textile.camera import CameraManager, CameraError, Frame, MjpegParser, MAX_FRAME_AGE, private_ip, stream_boundary
from textile.demo import drawing

# Synthetic test-only LAN address; no real camera config or credentials.
CAMERA_IP = "192.168.0.200"
BOUNDARY = b"espframe"
IMAGE = drawing("shirt", "#495e68")
PART = b"--" + BOUNDARY + b"\r\nContent-Type: image/jpeg\r\nContent-Length: " + str(len(IMAGE)).encode() + b"\r\nX-Timestamp: 0.0\r\n\r\n" + IMAGE + b"\r\n"

class Chunks(httpx.AsyncByteStream):
    def __init__(self, chunks):
        self.chunks = chunks
        self.closed = False
    async def __aiter__(self):
        for chunk in self.chunks:
            yield chunk
    async def aclose(self):
        self.closed = True

class FakeCamera:
    def __init__(self):
        self.calls = []
        self.response_status = 200
        self.stream_type = "multipart/x-mixed-replace; boundary=espframe"
        self.streams = []
    def __call__(self, request):
        self.calls.append((request.url.host, request.url.port, request.url.path))
        if request.url.path == "/capture":
            if self.response_status != 200:
                return httpx.Response(self.response_status,headers={"location":"http://127.0.0.1/"})
            return httpx.Response(200, headers={"content-type":"image/jpeg"},
                stream=Chunks([IMAGE[:20],IMAGE[20:]]))
        if request.url.path == "/stream":
            payload=PART+PART+b"--"+BOUNDARY+b"--\r\n"
            stream=Chunks([payload[i:i+113] for i in range(0,len(payload),113)])
            self.streams.append(stream)
            return httpx.Response(200, headers={"content-type":self.stream_type},stream=stream)
        return httpx.Response(404)

class CameraParserTests(unittest.TestCase):
    def test_fragmented_mjpeg(self):
        parser=MjpegParser(b"--"+BOUNDARY)
        payload=b"\r\n"+PART+PART+b"--"+BOUNDARY+b"--\r\n"
        frames=[]
        for i in range(0,len(payload),17):
            frames.extend(parser.feed(payload[i:i+17]))
        self.assertEqual(frames,[IMAGE,IMAGE])
        self.assertTrue(parser.ended)

    def test_malformed_and_oversized_frames(self):
        for header in [
            b"Content-Type: image/jpeg\r\nContent-Length: 99999999",
            b"Content-Type: text/html\r\nContent-Length: 10",
            b"Content-Type: image/jpeg\r\nContent-Length: 4\r\nContent-Length: 8",
            b"Content-Type: image/jpeg",
        ]:
            with self.subTest(header=header), self.assertRaises(CameraError):
                list(MjpegParser(b"--espframe").feed(b"--espframe\r\n"+header+b"\r\n\r\n"))
        with self.assertRaises(CameraError):
            list(MjpegParser(b"--espframe").feed(b"x"*9000))
        with self.assertRaises(CameraError):
            stream_boundary("text/html")

    def test_private_ip(self):
        for value in ("10.2.3.4","172.16.1.2","192.168.4.1"):
            self.assertEqual(private_ip(value),value)
        for value in ("127.0.0.1","169.254.169.254","8.8.8.8","localhost","192.168.0.2:8080",
                "http://192.168.0.2","192.168.0.2/path","::1","172.32.0.1","0.0.0.0"):
            with self.subTest(value=value), self.assertRaises(CameraError):
                private_ip(value)

class CameraManagerTests(unittest.IsolatedAsyncioTestCase):
    async def test_live_frame_is_used_without_second_camera_connection(self):
        fake=FakeCamera()
        manager=CameraManager(httpx.MockTransport(fake))
        await manager.connect(CAMERA_IP,"rail")
        generator, close=await manager.open_stream()
        try:
            part=await anext(generator)
            self.assertTrue(part.endswith(IMAGE+b"\r\n"))
            self.assertTrue(manager.status()["frame_ready"])
            with self.assertRaises(CameraError):
                await manager.open_stream()
            area, frame=await manager.snapshot("first")
            self.assertEqual(area,"rail")
            self.assertEqual(frame.image,IMAGE)
            manager.finish_snapshot(False)
            area2, frame2=await manager.snapshot("first")
            self.assertEqual((area,frame),(area2,frame2))
            manager.finish_snapshot(True)
            self.assertEqual([path for _,_,path in fake.calls],["/capture","/stream"])
            manager.latest=Frame(IMAGE,frame.captured_at,time.monotonic()-MAX_FRAME_AGE-1)
            with self.assertRaises(CameraError):
                await manager.snapshot("stale")
            manager.stop()
            with self.assertRaises(StopAsyncIteration):
                await anext(generator)
        finally:
            await generator.aclose()
            await close()
        self.assertTrue(fake.streams[0].closed)
        self.assertFalse(manager.status()["streaming"])
        self.assertFalse(manager.status()["frame_ready"])
        manager.disconnect()
        self.assertFalse(manager.status()["connected"])

class CameraApiTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.fake=FakeCamera()
        self.app=create_app(self.tmp.name,camera_transport=httpx.MockTransport(self.fake))
        self.client=TestClient(self.app)
        self.wardrobe=self.app.state.wardrobe
    def tearDown(self):
        self.client.close()
        self.tmp.cleanup()
    def connect(self):
        response=self.client.post("/api/live-camera/connect",json={"ip":CAMERA_IP,"area_id":"rail"})
        self.assertEqual(response.status_code,200,response.text)
        self.assertTrue(response.json()["connected"])
        self.assertNotIn(CAMERA_IP,json.dumps(response.json()))
    def test_auto_connection(self):
        response=self.client.post("/api/live-camera/connect",json={"ip":CAMERA_IP})
        self.assertEqual(response.json()["area_id"],"auto")
        snapshot=self.client.post("/api/live-camera/snapshot",json={"capture_id":str(uuid4())})
        self.assertEqual(snapshot.status_code,200,snapshot.text)
        self.assertEqual(len(self.wardrobe.state()["reviews"]),1)

    def test_test_frame_does_not_start_or_persist_capture(self):
        self.connect()
        r=self.client.get("/api/live-camera/test-frame")
        self.assertEqual(r.status_code,409)
        self.assertEqual([path for _,_,path in self.fake.calls],["/capture"])
        self.assertEqual(self.wardrobe.state()["reviews"],[])

    def test_connect_and_preview_do_not_persist_or_infer(self):
        self.connect()
        r=self.client.get("/api/live-camera/stream")
        self.assertEqual(r.status_code,200,r.text[:200] if r.status_code!=200 else "")
        self.assertIn("multipart/x-mixed-replace; boundary=textileframe",r.headers["content-type"])
        self.assertEqual(r.content.count(b"--textileframe"),2)
        self.assertEqual(r.headers["cache-control"],"no-store")
        self.assertEqual(r.headers["cross-origin-resource-policy"],"same-origin")
        self.assertEqual(self.wardrobe.state()["reviews"],[])
        self.assertEqual(list((self.wardrobe.store.root/"images").glob("*.jpg")),[])
        with self.wardrobe.store.tx() as c:
            self.assertEqual(c.execute("SELECT COUNT(*) FROM captures").fetchone()[0],0)
        self.assertEqual([path for _,_,path in self.fake.calls],["/capture","/stream"])
    def test_manual_snapshot_and_retry_use_existing_ingestion(self):
        self.connect()
        capture_id=str(uuid4())
        url="/api/live-camera/snapshot"
        first=self.client.post(url,json={"capture_id":capture_id})
        self.assertEqual(first.status_code,200,first.text)
        self.assertEqual(first.json()["status"],"processed")
        duplicate=self.client.post(url,json={"capture_id":capture_id})
        self.assertTrue(duplicate.json()["duplicate"])
        self.assertEqual(len(self.wardrobe.state()["reviews"]),1)
        self.assertEqual([path for _,_,path in self.fake.calls],["/capture","/capture"])
        self.assertEqual(self.client.post("/api/live-camera/disconnect").status_code,200)
        self.assertEqual(self.client.post(url,json={"capture_id":str(uuid4())}).status_code,409)
    def test_ip_and_unseen_area_rejected_without_network(self):
        for ip,area in [("127.0.0.1","rail"),("1.1.1.1","rail"),("http://192.168.4.1","rail"),
                        (CAMERA_IP,"drawer"),(CAMERA_IP,"missing")]:
            r=self.client.post("/api/live-camera/connect",json={"ip":ip,"area_id":area})
            self.assertIn(r.status_code,(400,422),r.text)
        self.assertEqual(self.fake.calls,[])
    def test_no_redirect_or_unexpected_stream(self):
        self.fake.response_status=302
        r=self.client.post("/api/live-camera/connect",json={"ip":CAMERA_IP,"area_id":"rail"})
        self.assertEqual(r.status_code,502)
        self.assertEqual(len(self.fake.calls),1)
        self.fake.response_status=200
        self.connect()
        self.fake.stream_type="text/html"
        r=self.client.get("/api/live-camera/stream")
        self.assertEqual(r.status_code,502)
        self.assertFalse(self.client.get("/api/live-camera/status").json()["streaming"])
    def test_failed_analysis_retries_same_frame_and_uuid(self):
        class Model:
            def __init__(self): self.calls=0
            def analyze(self,*args):
                self.calls+=1
                if self.calls==1: raise RuntimeError("synthetic model failure")
                return []
        model=Model()
        self.wardrobe.model=model
        self.connect()
        capture_id=str(uuid4())
        payload={"capture_id":capture_id}
        failure=self.client.post("/api/live-camera/snapshot",json=payload)
        self.assertEqual(failure.status_code,502,failure.text)
        self.assertFalse(self.client.get("/api/live-camera/status").json()["processing"])
        retry=self.client.post("/api/live-camera/snapshot",json=payload)
        self.assertEqual(retry.status_code,200,retry.text)
        self.assertEqual(model.calls,2)
        self.assertEqual([path for _,_,path in self.fake.calls],["/capture","/capture"])
        with self.wardrobe.store.tx() as c:
            self.assertEqual(c.execute("SELECT COUNT(*) FROM captures WHERE id=? AND status='processed'",(capture_id,)).fetchone()[0],1)
    def test_cloud_only_on_explicit_snapshot(self):
        class Model:
            def __init__(self): self.calls=0
            def analyze(self,*args): self.calls+=1;return []
        model=Model()
        self.wardrobe.model=model
        self.connect()
        self.assertEqual(self.client.get("/api/live-camera/stream").status_code,200)
        self.assertEqual(model.calls,0)
        r=self.client.post("/api/live-camera/snapshot",json={"capture_id":str(uuid4())})
        self.assertEqual(r.status_code,200,r.text)
        self.assertEqual(model.calls,1)

if __name__=="__main__": unittest.main()
