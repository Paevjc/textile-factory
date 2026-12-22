"""Synthetic scenario harness. Never represents real image inference."""
import io
from datetime import datetime, timezone
from pathlib import Path
from PIL import Image,ImageDraw
from .schemas import Proposal
from .service import uid

TEST_SHIRTS = (
    ("plaid.png", "Charcoal plaid"),
    ("plain-white.png", "Plain white"),
    ("slate-eyelets.png", "Slate with collar eyelets"),
    ("olive-short-sleeve.png", "Olive short-sleeve"),
    ("white-printed-sleeves.png", "White with printed sleeves"),
)

APPROVED_SHIRTS = (
    ("charcoal-eyelet-collar.jpg","Charcoal eyelet collar"),
    ("charcoal-plaid.jpg","Charcoal and cream plaid"),
    ("olive-short-sleeve.jpg","Olive short-sleeve"),
    ("plain-white.jpg","Plain white"),
    ("white-floral-sleeves.jpg","White floral sleeves"),
)

def load_approved_shirts(w):
    """Explicit, empty-catalog import; no provider call, no replacement of existing items."""
    with w.lock:
        if w.state()["garments"]: raise ValueError("Reference import requires an empty wardrobe to avoid duplicates.")
        folder=Path(__file__).resolve().parents[1]/"docs"/"wardrobe-references"
        fixtures=[((folder/file).read_bytes(),label) for file,label in APPROVED_SHIRTS]
        for raw,label in fixtures:
            w.enroll(raw,"shirt",label,"auto",0)
    return w.state()

def drawing(category,color,logo=False):
    im=Image.new("RGB",(360,360),"#ded9d0"); d=ImageDraw.Draw(im)
    if category in {"trousers","jeans","shorts"}:
        d.polygon([(110,50),(250,50),(260,310),(190,310),(180,170),(170,310),(100,310)],fill=color)
    else:
        d.polygon([(120,65),(240,65),(310,125),(270,190),(240,155),(240,305),(120,305),(120,155),(90,190),(50,125)],fill=color)
        d.arc((155,50,205,100),0,180,fill="white",width=3)
        if logo: d.rectangle((205,122,220,135),fill="white")
    b=io.BytesIO(); im.save(b,"JPEG"); return b.getvalue()

def proposal(action,category=None,color=None,g=None,candidates=None,evidence="distinct_new",count=None):
    return Proposal(action=action,garment_id=g,destination_area_id=None,candidates=candidates or [],category=category,color=color,pattern="solid" if category else None,
            confidence=0.98,evidence=evidence,frame=0,bbox=[100,100,900,930],count=count,reason="Synthetic scripted test evidence")

def scenario(w,step):
    if w.model is not None: raise ValueError("demo scenarios disabled in cloud mode")
    with w.lock:
        gs=w.state()["garments"]
        if step=="test-shirts":
            if gs: raise ValueError("Test shirts require an empty demo catalog")
            folder=Path(__file__).resolve().parents[1]/"static"/"fixtures"/"shirts"
            fixtures=[((folder/file).read_bytes(),label) for file,label in TEST_SHIRTS]
            for raw,label in fixtures:
                w.enroll(raw,"shirt",label,"auto",18)
        elif step=="setup":
            if gs: raise ValueError("setup requires empty demo catalog")
            for cat,col,pixel,logo,area in [("shirt","black","#343434",False,"rail"),("shirt","black","#343434",True,"rail"),
                    ("jacket","brown","#845838",False,"rail"),("t-shirt","white","#ffffff",False,"drawer"),("trousers","beige","#c9af81",False,"shelf")]:
                w.capture(uid(),area,"demo",datetime.now(timezone.utc).isoformat(),[drawing(cat,pixel,logo)],fixture=[proposal("add",cat,col)])
        else:
            jacket=next((g for g in gs if g["category"]=="jacket"),None)
            if not jacket: raise ValueError("run setup first")
            shirts=[g["id"] for g in gs if g["category"]=="shirt"]
            at=datetime.now(timezone.utc).isoformat()
            if step=="remove": ps=[proposal("remove",g=jacket["id"],evidence="observed_removal")]
            elif step=="return": ps=[proposal("present",g=jacket["id"],evidence="visible_in_storage")]
            elif step=="ambiguous": ps=[proposal("count",candidates=shirts,evidence="confirmed_count",count=1)]
            elif step=="empty-hanger": ps=[]
            elif step=="rescan": ps=[proposal("present",g=jacket["id"],evidence="visible_in_storage")]
            else: raise ValueError("unknown scenario")
            w.capture(uid(),"rail","demo",at,[drawing("jacket","#845838")],fixture=ps)
    return w.state()
