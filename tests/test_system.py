import json
import tempfile
import unittest
from datetime import datetime, timezone, timedelta
from uuid import uuid4
from fastapi.testclient import TestClient
import httpx
from textile.api import create_app
from textile.demo import drawing, proposal
from textile.models import Astra

def at(delta=0): return (datetime.now(timezone.utc)+timedelta(seconds=delta)).isoformat()
def uid(): return str(uuid4())

class System(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.app=create_app(self.tmp.name)
        self.client=TestClient(self.app)
        self.w=self.app.state.wardrobe
    def tearDown(self):
        self.client.close();self.tmp.cleanup()
    def post(self,path,payload=None):
        r=self.client.post(path,json=payload or {})
        self.assertLess(r.status_code,300,r.text)
        return r.json()
    def seed(self):
        self.post("/api/demo/setup")
        return self.w.state()["garments"]
    def test_setup_rescan_remove_return_empty_hanger(self):
        gs=self.seed(); self.assertEqual(len(gs),5)
        jacket=next(g for g in gs if g["category"]=="jacket")
        status=lambda:next(g["availability"] for g in self.w.state()["garments"] if g["id"]==jacket["id"])
        self.post("/api/demo/rescan");self.assertEqual(len(self.w.state()["garments"]),5)
        self.post("/api/demo/remove");self.assertEqual(status(),"out")
        self.post("/api/demo/empty-hanger");self.assertEqual(status(),"out")
        self.post("/api/demo/return");self.assertEqual(status(),"available")
        self.assertEqual(self.w.state()["history"],[])
    def test_ambiguous_count_and_hidden_folded(self):
        gs=self.seed();self.post("/api/demo/ambiguous")
        s=self.w.state();self.assertEqual(len(s["garments"]),5)
        self.assertEqual([g["availability"] for g in s["garments"] if g["category"]=="shirt"],["uncertain","uncertain"])
        self.assertEqual(next(g["availability"] for g in s["garments"] if g["category"]=="t-shirt"),"available")
        self.assertEqual(s["reviews"][0]["proposal"]["count"],1)
    def test_late_confirmation_preserves_return_and_history(self):
        gs=self.seed()
        self.post("/api/demo/remove");selection=self.w.state()["suggestions"][0]
        self.post("/api/demo/return")
        g=selection["ids"][0];pants=next(x["id"] for x in gs if x["category"]=="trousers")
        self.post("/api/wear",{"garment_ids":[g,pants],"worn_at":at(),"suggestion_id":selection["id"]})
        state=self.w.state()
        self.assertEqual(len(state["history"]),1)
        self.assertEqual(next(x["availability"] for x in state["garments"] if x["id"]==g),"available")
        self.assertEqual(state["history"][0]["worn_at"],selection["selection_at"])
        self.assertEqual(self.client.post("/api/wear",json={"garment_ids":[g,pants],"worn_at":at(),"suggestion_id":selection["id"]}).status_code,400)
    def test_favorites_plans_warnings_independent(self):
        gs=self.seed();top=next(g["id"] for g in gs if g["category"]=="shirt");other=next(g["id"] for g in gs if g["category"]=="t-shirt");bottom=next(g["id"] for g in gs if g["category"]=="trousers")
        self.post("/api/wear",{"garment_ids":[top,bottom],"worn_at":at()})
        f=self.post("/api/favorites",{"name":"Sample","garment_ids":[top,bottom]})["id"]
        for date in ["2027-01-01","2027-01-02"]:self.post("/api/plans",{"favorite_id":f,"date":date})
        self.post("/api/plans",{"favorite_id":f,"date":"2027-01-01","garment_ids":[other,bottom]})
        s=self.w.state();self.assertEqual(s["favorites"][0]["ids"],[top,bottom])
        self.assertEqual(s["plans"][0]["ids"],[other,bottom]);self.assertEqual(s["plans"][1]["ids"],[top,bottom])
        self.assertEqual(len(s["history"]),1)
    def test_two_confirmed_outfits_same_day(self):
        gs=self.seed();tops=[g["id"] for g in gs if g["category"]=="shirt"];pants=next(g["id"] for g in gs if g["category"]=="trousers")
        for top in tops:self.post("/api/wear",{"garment_ids":[top,pants],"worn_at":at()})
        self.assertEqual(len(self.w.state()["history"]),2)
    def test_manual_folded_selection_and_return(self):
        g=next(g for g in self.seed() if g["category"]=="t-shirt")
        pants=next(x["id"] for x in self.w.state()["garments"] if x["category"]=="trousers")
        self.post("/api/wear",{"garment_ids":[g["id"],pants],"worn_at":at()})
        self.post("/api/garments/"+g["id"]+"/put-away",{"area_id":"drawer"})
        self.assertEqual(next(x["availability"] for x in self.w.state()["garments"] if x["id"]==g["id"]),"available")
    def test_manual_upload_review_and_idempotency(self):
        image=drawing("shirt","blue");i=uid()
        payload={"capture_id":i,"area_id":"rail","source":"phone","captured_at":at()}
        for _ in range(2):
            res=self.client.post("/api/captures",data=payload,files=[("files",("test.jpg",image,"image/jpeg"))])
            self.assertEqual(res.status_code,200,res.text)
        self.assertEqual(len(self.w.state()["reviews"]),1)
        review=self.w.state()["reviews"][0]
        self.post("/api/reviews/"+review["id"],{"action":"add","category":"shirt","color":"blue"})
        self.assertEqual(len(self.w.state()["garments"]),1)
        self.assertEqual(self.client.post("/api/captures",data=payload,files=[("files",("bad.jpg",b"bad","image/jpeg"))]).status_code,400)
    def test_camera_endpoint(self):
        image=drawing("shirt","blue");i=uid()
        for _ in range(2):
            r=self.client.post("/api/camera/rail",content=image,headers={"content-type":"image/jpeg","x-capture-id":i});self.assertEqual(r.status_code,200,r.text)
        self.assertEqual(len(self.w.state()["reviews"]),1)
    def test_recommendation_only_available(self):
        gs=self.seed();g=next(x for x in gs if x["category"]=="jacket")
        self.post("/api/demo/remove")
        out=self.post("/api/recommend",{"occasion":"casual"})["outfits"]
        self.assertTrue(out);self.assertTrue(all(g["id"] not in x["ids"] for x in out))
        self.assertEqual(len(self.w.state()["history"]),0)
    def test_model_bad_id_atomic_and_stale_capture(self):
        gs=self.seed();j=next(g for g in gs if g["category"]=="jacket")
        image=drawing("jacket","brown")
        with self.assertRaises(ValueError): self.w.capture(uid(),"rail","demo",at(),[image],fixture=[proposal("remove",g="invalid",evidence="observed_removal")])
        self.post("/api/demo/remove")
        self.w.capture(uid(),"rail","demo",at(-60),[image],fixture=[proposal("present",g=j["id"],evidence="visible_in_storage")])
        self.assertEqual(next(g["availability"] for g in self.w.state()["garments"] if g["id"]==j["id"]),"out")
    def test_absence_not_remove(self):
        j=next(g for g in self.seed() if g["category"]=="jacket")
        self.w.capture(uid(),"rail","demo",at(),[drawing("jacket","brown")],fixture=[proposal("remove",g=j["id"],evidence="absence")])
        self.assertEqual(next(g["availability"] for g in self.w.state()["garments"] if g["id"]==j["id"]),"available")
    def test_count_review_keeps_unresolved_members(self):
        self.seed();self.post("/api/demo/ambiguous")
        r=self.w.state()["reviews"][0];g=r["proposal"]["candidates"][0]
        self.post("/api/reviews/"+r["id"],{"action":"present","garment_id":g})
        r=self.w.state()["reviews"][0]
        self.assertEqual(len(r["proposal"]["candidates"]),1)
        self.assertEqual(r["proposal"]["count"],0)
        self.post("/api/reviews/"+r["id"],{"action":"remove","garment_id":r["proposal"]["candidates"][0]})
        self.assertEqual(self.w.state()["reviews"],[])
    def test_move_visible_area_preserves_availability(self):
        from textile.schemas import Area
        j=next(g for g in self.seed() if g["category"]=="jacket")
        dest=self.w.add_area(Area(name="Visible shelf",kind="shelf",visible=True))
        p=proposal("present",g=j["id"],evidence="visible_in_storage")
        p.destination_area_id=dest
        self.w.capture(uid(),"rail","camera",at(),[drawing("jacket","brown")],fixture=[p])
        item=next(g for g in self.w.state()["garments"] if g["id"]==j["id"])
        self.assertEqual(item["area_id"],dest);self.assertEqual(item["availability"],"available")
    def test_restart_and_http_assets(self):
        self.seed()
        new=TestClient(create_app(self.tmp.name))
        self.assertEqual(len(new.get("/api/state").json()["garments"]),5)
        for path in ["/","/static/app.js","/static/style.css","/openapi.json"]:self.assertEqual(new.get(path).status_code,200)
        new.close()
    def test_duplicate_new_crop_needs_review_not_duplicate(self):
        self.seed()
        self.w.capture(uid(),"rail","demo",at(),[drawing("jacket","#845838")],fixture=[proposal("add","jacket","brown")])
        self.assertEqual(len(self.w.state()["garments"]),5)
        self.assertEqual(len(self.w.state()["reviews"]),1)
    def test_bulk_returns_and_removed_but_not_worn(self):
        gs=self.seed();ids=[g["id"] for g in gs if g["category"] in {"shirt","jacket"}]
        self.w.capture(uid(),"rail","demo",at(),[drawing("jacket","brown")],fixture=[proposal("remove",g=g,evidence="observed_removal") for g in ids])
        sel=self.w.state()["suggestions"][0]
        self.post("/api/wear",{"garment_ids":[ids[0]],"worn_at":at(),"suggestion_id":sel["id"]})
        self.assertTrue(all(g["availability"]=="out" for g in self.w.state()["garments"] if g["id"] in ids))
        self.w.capture(uid(),"rail","demo",at(),[drawing("jacket","brown")],fixture=[proposal("present",g=g,evidence="visible_in_storage") for g in ids])
        self.assertTrue(all(g["availability"]=="available" for g in self.w.state()["garments"] if g["id"] in ids))
        self.assertEqual(len(self.w.state()["history"]),1)
    def test_cloud_review_default_and_invalid_ranking_fallback(self):
        class Model:
            def analyze(self,*args): return [proposal("add","shirt","blue")]
            def rank(self,*args): return [{"candidate_id":999,"reason":"invalid"}]
        with tempfile.TemporaryDirectory() as tmp:
            w=create_app(tmp,model=Model()).state.wardrobe
            w.capture(uid(),"rail","phone",at(),[drawing("shirt","blue")])
            self.assertEqual(w.state()["garments"],[])
            self.assertEqual(len(w.state()["reviews"]),1)
        self.seed();self.w.model=Model()
        self.assertTrue(self.w.recommend("casual"))
        self.assertEqual(self.w.state()["history"],[])
    def test_cloud_adapter_contract_mock(self):
        def handler(request):
            data=json.loads(request.content)
            self.assertEqual(data["model"],"gpt-6.3-astra")
            self.assertFalse(data["store"])
            self.assertTrue(data["text"]["format"]["strict"])
            self.assertTrue(any(x["type"]=="input_image" for x in data["input"][0]["content"]))
            return httpx.Response(200,json={"status":"completed","output":[{"type":"message","content":[{"type":"output_text","text":json.dumps({"proposals":[proposal("add","shirt","blue").model_dump()]})}]}]})
        client=httpx.Client(transport=httpx.MockTransport(handler))
        with tempfile.TemporaryDirectory() as tmp:
            app=create_app(tmp,model=Astra(client),threshold=0.95)
            w=app.state.wardrobe
            w.capture(uid(),"rail","phone",at(),[drawing("shirt","blue")])
            self.assertEqual(len(w.state()["garments"]),1)
        client.close()

if __name__=="__main__": unittest.main()
