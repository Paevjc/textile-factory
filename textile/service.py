import hashlib
import io
import itertools
import json
import os
import threading
from pathlib import Path
from tempfile import TemporaryDirectory
from datetime import datetime, timezone, date, timedelta
from uuid import uuid4
from PIL import Image, ImageOps
from .schemas import Proposal, TrackingDecision, now, timestamp
from .store import Store, records, decoded
from .flats import illustration, signature, nearest, changed_view

TOP={"t-shirt","shirt","polo","sweater"}
BOTTOM={"trousers","jeans","shorts"}
MAX_BYTES=6*1024*1024

class MotionProcessingError(Exception):
    """A validated camera batch failed analysis and can be retried."""

def uid(): return str(uuid4())
def dump(x): return json.dumps(x,separators=(",",":"))

def scene_hint(proposal):
    box=proposal.get("bbox")
    if not box: return ""
    x,y=(box[0]+box[2])//2,(box[1]+box[3])//2
    position=("upper","middle","lower")[y*3//1000]+" "+("left","centre","right")[x*3//1000]
    kind=proposal.get("storage","unknown")
    return position if kind=="unknown" else f"{kind} · {position}"
def jpeg(raw):
    if not 0<len(raw)<=MAX_BYTES: raise ValueError("invalid image size")
    with Image.open(io.BytesIO(raw)) as im:
        if im.format not in {"JPEG","PNG","WEBP"} or im.width*im.height>16_000_000:
            raise ValueError("unsupported image or dimensions")
        im=ImageOps.exif_transpose(im).convert("RGB")
        im.thumbnail((1280,1280))
        out=io.BytesIO(); im.save(out,"JPEG",quality=88)
        return out.getvalue()

class Wardrobe:
    def __init__(self, root, model=None, threshold=None):
        self.store=Store(root)
        self.model=model
        self.threshold=threshold
        self.lock=threading.RLock()
        self.track_threshold=float(os.getenv("TEXTILE_TRACK_CONFIDENCE","0.85"))
        self.track_limit=int(os.getenv("TEXTILE_TRACK_MAX_EVENTS_PER_HOUR","12"))
        if not 0<self.track_threshold<=1 or not 1<=self.track_limit<=120:
            raise ValueError("invalid live tracking confidence or hourly event limit")
        if threshold is not None and not 0<threshold<=1: raise ValueError("threshold must be in (0,1]")

    def state(self):
        with self.store.tx() as c:
            return {"areas":records(c.execute("SELECT * FROM areas ORDER BY name")),
             "tracking_reviews":self._tracking_reviews(c),
             "garments":records(c.execute("""SELECT g.*,i.art,i.swatch,h.description AS scene_hint,
                 (SELECT count(*) FROM examples e WHERE e.garment_id=g.id AND e.kind='confirmed') AS learned
                 FROM active_garments g LEFT JOIN illustrations i ON i.garment_id=g.id
                 LEFT JOIN scene_hints h ON h.garment_id=g.id AND h.observed_at=g.updated_at ORDER BY category,id""")),
             "archived_garments":records(c.execute("""SELECT g.id,g.category,g.color,'deleted' AS availability
                 FROM garments g JOIN deleted_garments d ON d.id=g.id""")),
             # Show the entire before/after sequence for manual review, including offline.
             "reviews":[decoded(r,"proposal","motion_frames") for r in c.execute("""
                SELECT r.*,c.area_id,c.captured_at,json_extract(c.frames,'$[#-1]') AS latest,
                       CASE WHEN c.source='motion' THEN c.frames ELSE 'null' END AS motion_frames
                FROM reviews r JOIN captures c ON r.capture_id=c.id WHERE r.status='pending'""")],
             "suggestions":[decoded(r,"ids","review_ids") for r in c.execute("SELECT * FROM suggestions WHERE confirmed=0 ORDER BY created_at DESC")],
             "history":[decoded(r,"ids") for r in c.execute("SELECT * FROM history ORDER BY worn_at DESC")],
             "favorites":[decoded(r,"ids") for r in c.execute("SELECT * FROM favorites")],
             "plans":[decoded(r,"ids") for r in c.execute("SELECT * FROM plans ORDER BY date")]}

    def add_area(self,a):
        i=uid()
        with self.store.tx() as c:
            c.execute("INSERT INTO areas VALUES(?,?,?,?)",(i,a.name,a.kind,a.visible))
        return i

    def _write_image(self, raw, suffix=".jpg"):
        name="images/"+hashlib.sha256(raw).hexdigest()+suffix
        path=self.store.root/name
        if not path.exists(): path.write_bytes(raw)
        return name

    def enroll(self, raw, category, color, area, tolerance):
        photo=jpeg(raw)
        art,swatch=illustration(photo,tolerance)
        with self.lock,self.store.tx() as c:
            if not c.execute("SELECT 1 FROM areas WHERE id=?",(area,)).fetchone():
                raise ValueError("unknown area")
            ref=self._write_image(photo)
            if c.execute("SELECT 1 FROM active_garments WHERE ref=?",(ref,)).fetchone():
                raise ValueError("This front photo is already in your wardrobe.")
            at=now()
            g=self._new(c,category,color.strip() or swatch,"unknown",area,at,ref,None)
            c.execute("INSERT INTO illustrations VALUES(?,?,?)",(g,self._write_image(art,".png"),swatch))
            with Image.open(io.BytesIO(art)) as cut:
                features=signature(cut,cut.getchannel("A"))
            c.execute("INSERT INTO examples VALUES(?,?,?,?,?)",(g,ref,dump(features),at,"front"))
            return g

    def add_tracking_reference(self,g,raw):
        """An explicitly labeled close-up; never learn automatically from event guesses."""
        photo=jpeg(raw)
        with Image.open(io.BytesIO(photo)) as im:
            if min(im.size)<32: raise ValueError("Choose a larger photo")
            features=signature(im)
        with self.lock,self.store.tx() as c:
            garment=c.execute("SELECT ref FROM active_garments WHERE id=?",(g,)).fetchone()
            if not garment: raise ValueError("unknown garment")
            ref="images/"+hashlib.sha256(photo).hexdigest()+".jpg"
            if c.execute("SELECT 1 FROM active_garments WHERE ref=?",(ref,)).fetchone() or c.execute(
                    "SELECT 1 FROM examples WHERE ref=?",(ref,)).fetchone():
                raise ValueError("This reference photo is already enrolled.")
            self._write_image(photo)
            c.execute("INSERT INTO examples VALUES(?,?,?,?,?)",(g,ref,dump(features),now(),"confirmed"))
        return {"ok":True}

    def delete_garment(self,g):
        with self.lock,self.store.tx() as c:
            if not c.execute("SELECT 1 FROM garments WHERE id=?",(g,)).fetchone():
                return False
            c.execute("INSERT OR IGNORE INTO deleted_garments VALUES(?)",(g,))
            for row in c.execute("SELECT * FROM reviews WHERE status='pending'").fetchall():
                p=json.loads(row["proposal"])
                if g not in p["candidates"] and p["garment_id"]!=g: continue
                p["candidates"]=[candidate for candidate in p["candidates"] if candidate!=g]
                if p["garment_id"]==g: p["garment_id"]=None
                if p["garment_id"] or p["candidates"]:
                    if p["action"]=="count":
                        p.update(action="review",count=None,reason="Candidate list changed after a garment was deleted.")
                    c.execute("UPDATE reviews SET proposal=? WHERE id=?",(dump(p),row["id"]))
                else:
                    c.execute("UPDATE reviews SET status='dismissed' WHERE id=?",(row["id"],))
            for row in c.execute("SELECT id,ids FROM suggestions WHERE confirmed=0").fetchall():
                if g in json.loads(row["ids"]):
                    c.execute("DELETE FROM suggestions WHERE id=?",(row["id"],))
            return True

    def _local_review(self, paths, prior, area, at):
        # Compare only photos of the same storage area. Never auto-apply a local match.
        views=paths if len(paths)>1 or not prior else [json.loads(prior["frames"])[-1],*paths]
        box=None
        if len(views)>1:
            with Image.open(self.store.root/views[0]) as before, Image.open(self.store.root/views[-1]) as after:
                box=changed_view(before,after)
        p=Proposal(action="review",garment_id=None,destination_area_id=None,candidates=[],
            category=None,color=None,pattern=None,confidence=0,evidence="partial",
            frame=0 if box else len(views)-1,bbox=box,count=None,
            reason="Earlier view of a changed region. Check the latest frame before confirming." if box
            else "Check the garment in this scan. No removal inferred.")
        with Image.open(self.store.root/self._crop(views,p)) as image,self.store.tx() as c:
            p.candidates=nearest(c,image,area,at)
        if p.candidates: p.reason+=" Possible colour matches, closest first."
        return views,[p]

    def _tracking_references(self,c,area,cutoff):
        """Include known returns even when every matching garment is currently out."""
        return records(c.execute("""SELECT * FROM active_garments
            WHERE ref IS NOT NULL AND updated_at<=? AND (availability='out' OR
              (availability='available' AND (?='auto' OR area_id IN (?, 'auto'))))
            ORDER BY id""",(cutoff,area,area)))

    def _tracking_packet(self,garments,examples,photos):
        """Order all candidates by a weak local colour hint, never exclude or auto-match."""
        from .tracking import focus_views
        crops=focus_views(photos[0],photos[-1])
        queries=[signature(im) for im in crops] if crops else None
        hints=[]
        for garment in garments:
            gid=garment["id"]
            views=examples.get(gid,[])
            # A removal candidate should resemble Before; a return candidate After.
            query=queries[garment["availability"]=="out"] if queries else None
            distances=[]
            for view in views:
                if query is None: continue
                try:
                    f=json.loads(view["features"])
                    if isinstance(f,list) and len(f)==len(query) and all(isinstance(v,(int,float)) and 0<=v<=1 for v in f):
                        distances.append(sum(abs(a-b) for a,b in zip(query,f)))
                except (TypeError,ValueError):
                    pass  # legacy/corrupt colour hints must not prevent cloud matching
            score=min(distances,default=2.0)
            alternate=next((v["ref"] for v in views if v["kind"]=="confirmed" and v["ref"]!=garment["ref"]),None)
            hints.append((score,dict(garment),alternate))
        hints.sort(key=lambda item:item[0])
        # At most three extra example photos; no extra API requests or silent
        # exclusion of similar-looking candidates by the colour-only heuristic.
        remaining=3
        for _,garment,alternate in hints:
            if alternate and remaining:
                garment["alternate_ref"]=alternate
                remaining-=1
        return [g for _,g,_ in hints]

    def _tracking_reviews(self,c):
        """Expose pending decisions without keeping camera photos or stale choices."""
        pending=[]
        for row in c.execute("""SELECT id,captured_at,result FROM live_removals
                WHERE json_extract(result,'$.status')='review' ORDER BY captured_at DESC"""):
            item=json.loads(row["result"])
            eligible=self._tracking_references(c,item["area_id"],item["changed_at"])
            eligible_ids={g["id"] for g in eligible}
            ids=[gid for gid in item["candidates"] if gid in eligible_ids]
            if ids and (item["garment_id"] is None or item["garment_id"] in ids):
                pending.append(dict(item,event_id=row["id"],captured_at=row["captured_at"],candidates=ids))
        return pending

    def _record_change(self,c,event_id,area,at,garment,action,reason):
        """Apply only the direction compatible with the garment's recorded state."""
        returned=action=="return"
        expected="out" if returned else "available"
        if garment["availability"]!=expected:
            raise ValueError("Garment availability has changed. Refresh the wardrobe.")
        gid=garment["id"]
        changed=self._transition(c,gid,"present" if returned else "remove",area if returned else None,
                                 at,reason,event_id)
        if not changed:
            raise ValueError("The garment was updated more recently. Refresh the wardrobe.")
        name=garment["color"]+" "+garment["category"]
        return {"status":"returned" if returned else "removed","garment_id":gid,
                "reason":name+(" marked available." if returned else " marked unavailable.")}

    def resolve_tracking(self,event_id,action,gid):
        """Confirm a pending event at its observation time, never over a later edit."""
        with self.lock,self.store.tx() as c:
            row=c.execute("SELECT captured_at,result FROM live_removals WHERE id=?",(event_id,)).fetchone()
            if not row or (item:=json.loads(row["result"]))["status"]!="review":
                raise ValueError("This change is no longer awaiting confirmation.")
            if action=="dismiss":
                result={"status":"dismissed","garment_id":None,"reason":"Inventory unchanged."}
            else:
                eligible=self._tracking_references(c,item["area_id"],item["changed_at"])
                garment=next((g for g in eligible if g["id"]==gid),None)
                if action not in ("remove","return") or gid not in item["candidates"] or not garment:
                    raise ValueError("This garment is no longer eligible. Refresh the wardrobe.")
                result=self._record_change(c,event_id,item["area_id"],row["captured_at"],
                                           garment,action,"Confirmed camera change")
            c.execute("UPDATE live_removals SET result=? WHERE id=?",(dump(result),event_id))
            return result

    def _apply_tracking(self,c,event_id,area,at,cutoff,garments,decision,has_motion,threshold):
        """Check identity, chronology and frame-specific evidence before updating SQLite."""
        def unchanged(reason):
            """Explain the failed check without echoing model-provided identifiers."""
            return {"status":"unchanged","reason":reason,"garment_id":None}
        if not decision.same_view:
            return unchanged("The camera views did not align. Keep the same framing and try again.")
        if decision.action=="unchanged" and decision.garment_id is None and decision.evidence=="none":
            return unchanged("The model found no lasting removal or return. Inventory unchanged.")
        # A manual correction or deletion during inference takes precedence.
        current={g["id"]:g for g in self._tracking_references(c,area,cutoff)}
        eligible={g["id"]:g for g in garments if current.get(g["id"])==g}
        gid=decision.garment_id
        if gid is not None and gid not in {g["id"] for g in garments}:
            return unchanged("The model did not select a valid catalog reference. Inventory unchanged.")
        if not eligible or (gid is not None and gid not in eligible):
            return unchanged("The catalog changed after this observation. The newer inventory was kept.")
        garment=eligible.get(gid)
        if not garment:
            reason="The change could not be matched to one garment. Choose the item in Wardrobe."
        elif decision.action in {"review","unchanged"}:
            reason="The model suggested a garment but could not verify the change. Confirm it in Wardrobe."
        elif decision.action=="remove" and garment["availability"]=="out":
            return unchanged("This garment is already marked unavailable.")
        elif decision.action=="return" and garment["availability"]=="available":
            return unchanged("This garment is already marked available.")
        elif decision.action=="remove" and not (decision.evidence=="carried_out_in_final"
                or (has_motion and decision.evidence=="leaving_in_motion")):
            reason="No photo clearly showed the garment leaving storage. Confirm the removal in Wardrobe."
        elif decision.action=="return" and decision.evidence!="stored_in_final":
            reason="The final photo did not clearly show the garment back in storage. Confirm in Wardrobe."
        elif decision.identity_confidence<threshold:
            reason=f"Garment identity scored below the {threshold*100:g}% automatic update threshold. Confirm the match."
        elif decision.change_confidence<threshold:
            reason=f"Removal or return evidence scored below the {threshold*100:g}% automatic update threshold. Confirm the change."
        else:
            return self._record_change(c,event_id,area,at,garment,decision.action,
                                       "Live tracking: "+decision.reason[:240])
        # Save the limited choice set and observation time for later confirmation.
        return {"status":"review","reason":reason,
                "garment_id":gid,"action":decision.action if decision.action in {"remove","return"} else None,
                "area_id":area,"changed_at":cutoff,"candidates":list(eligible)}

    def track_change(self, capture_id, area_id, captured_at, raw_frames, *, changed_at=None, model=None, confidence=None):
        """Reserve once, compare outside the write lock, then commit the result and event together."""
        from .tracking import valid_sequence
        threshold=self.track_threshold if confidence is None else confidence
        if not 0<threshold<=1: raise ValueError("Invalid tracking confidence")
        at=timestamp(captured_at)
        cutoff=timestamp(changed_at) if changed_at else at
        if cutoff>at or datetime.fromisoformat(at)>datetime.now(timezone.utc)+timedelta(minutes=5):
            raise ValueError("invalid camera event time")
        photos=[jpeg(raw) for raw in raw_frames]
        digest=hashlib.sha256(dump([area_id,at,cutoff]+[hashlib.sha256(p).hexdigest() for p in photos]).encode()).hexdigest()
        def outcome(status,reason):
            return {"status":status,"reason":reason,"garment_id":None}
        if not valid_sequence(photos):
            return outcome("unchanged","No comparable settled change. Inventory unchanged.")
        if not self.model:
            return outcome("unconfigured","Cloud tracking is not configured.")
        with self.store.tx() as c:
            prior=c.execute("SELECT digest,result FROM live_removals WHERE id=?",(capture_id,)).fetchone()
            if prior:
                if prior["digest"]!=digest: raise ValueError("capture ID reused for a different sequence")
                return json.loads(prior["result"])
            if not c.execute("SELECT 1 FROM areas WHERE id=? AND visible=1",(area_id,)).fetchone():
                raise ValueError("invalid camera area")
            garments=self._tracking_references(c,area_id,cutoff)
            if not garments: return outcome("unchanged","No eligible garment references to match.")
            if len(garments)>20:
                return outcome("limit","Live tracking supports up to 20 references. No request was sent.")
            since=(datetime.now(timezone.utc)-timedelta(hours=1)).isoformat()
            if c.execute("SELECT count(*) FROM live_removals WHERE attempted_at>=?",(since,)).fetchone()[0]>=self.track_limit:
                return outcome("limit","Hourly cloud event limit reached. Tracking stopped.")
            # Reuse the original table so upgrades retain their rolling budget and event history.
            c.execute("INSERT INTO live_removals VALUES(?,?,?,?,?)",
                      (capture_id,at,digest,now(),dump(outcome("failed","Analysis interrupted. Start a new event."))))
            examples={g["id"]:records(c.execute(
                """SELECT ref,features,kind FROM examples WHERE garment_id=? AND created_at<=?
                    ORDER BY created_at DESC LIMIT 8""",(g["id"],cutoff))) for g in garments}
        try:
            packet=self._tracking_packet(garments,examples,photos)
            # Preserve the original immutable garment rows for chronology checks,
            # but use the same candidate order in the prompt and pending choice.
            by_id={g["id"]:g for g in garments}
            garments=[by_id[g["id"]] for g in packet]
            response=self.model.compare_wardrobe(photos,packet,self.store.root,model=model)
            decision=TrackingDecision.model_validate(response)
        except Exception:
            decision=None
        with self.store.tx() as c:
            if decision is None:
                result=outcome("failed","Cloud analysis failed. Tracking stopped. Inventory unchanged.")
            else:
                result=self._apply_tracking(c,capture_id,area_id,at,cutoff,garments,decision,len(photos)==3,threshold)
                result.update(confidence=decision.confidence,
                              identity_confidence=decision.identity_confidence if decision.garment_id is not None else 0.0,
                              change_confidence=decision.change_confidence,
                              model_reason=decision.reason)
            c.execute("UPDATE live_removals SET result=? WHERE id=?",(dump(result),capture_id))
            return result

    def set_availability(self,g,available):
        with self.lock,self.store.tx() as c:
            row=c.execute("SELECT * FROM active_garments WHERE id=?",(g,)).fetchone()
            if not row: raise ValueError("unknown garment")
            self._transition(c,g,"present" if available else "remove",
                             (row["last_area_id"] or "auto") if available else None,now(),"Manual wardrobe correction")

    def removal_test(self, raw_frames):
        photos=[jpeg(raw) for raw in raw_frames]
        # Compare on the existing matcher without writing captures, images or inventory.
        with Image.open(io.BytesIO(photos[0])) as before, Image.open(io.BytesIO(photos[-1])) as after:
            box=changed_view(before,after)
            if not self.model:
                if not box:
                    return {"candidates":[],"mode":"offline","reason":"No isolated change found. A missing or hidden item is not proof of removal."}
                rect=tuple(round(n*size/1000) for n,size in zip(box,(*before.size,*before.size)))
                with self.store.tx() as c:
                    ids=nearest(c,before.crop(rect),"auto",now())
                return {"candidates":ids,"mode":"offline",
                        "reason":"Ranked by colour in the changed region of the earlier frame. Change alone does not confirm removal."}
        with self.store.tx() as c:
            area=dict(c.execute("SELECT * FROM areas WHERE id='auto'").fetchone())
            garments=records(c.execute("SELECT * FROM active_garments"))
        with TemporaryDirectory() as tmp:
            paths=[Path(tmp)/f"{i}.jpg" for i in range(len(photos))]
            for path,photo in zip(paths,photos): path.write_bytes(photo)
            proposals=self.model.analyze(paths,[],garments,[],area,[area],self.store.root)
        known={g["id"] for g in garments}
        candidates=[]
        for p in proposals:
            if p.action=="remove" and p.evidence=="observed_removal":
                for g in [p.garment_id,*p.candidates]:
                    if g in known and g not in candidates: candidates.append(g)
        return {"candidates":candidates[:3],"mode":"cloud",
                "reason":"Cloud vision proposed matches from observed removal." if candidates else
                "Cloud vision did not identify a removal it could support from the sequence."}

    def capture(self, capture_id, area_id, source, captured_at, raw_frames, fixture=None):
        if source not in {"camera","motion","phone","setup","demo"}: raise ValueError("unknown source")
        at=timestamp(captured_at)
        if datetime.fromisoformat(at)>datetime.now(timezone.utc)+timedelta(minutes=5):
            raise ValueError("capture timestamp in future")
        if not 1<=len(raw_frames)<=4: raise ValueError("provide 1–4 chronological frames")
        if source=="motion" and len(raw_frames) not in (2,3): raise ValueError("invalid camera sequence")
        data=[jpeg(raw) for raw in raw_frames]
        digest=hashlib.sha256(dump([area_id,source,at]+[hashlib.sha256(b).hexdigest() for b in data]).encode()).hexdigest()
        with self.lock:
            with self.store.tx() as c:
                old=c.execute("SELECT * FROM captures WHERE id=?",(capture_id,)).fetchone()
                if old:
                    if old["digest"]!=digest: raise ValueError("capture ID reused for different payload")
                    if old["status"]!="failed": return {"id":capture_id,"status":old["status"],"duplicate":True}
                    c.execute("DELETE FROM captures WHERE id=?",(capture_id,))
                area=c.execute("SELECT * FROM areas WHERE id=?",(area_id,)).fetchone()
                if not area: raise ValueError("unknown area")
                if source in {"camera","motion"} and not area["visible"]: raise ValueError("camera area not marked visible")
                # A fixed camera supplies its own baseline, even after a phone or setup scan.
                prior=None
                if source!="motion":
                    prior=c.execute("""SELECT frames FROM captures WHERE area_id=? AND captured_at<? AND status='processed'
                        AND (area_id!='auto' OR source=?) ORDER BY captured_at DESC LIMIT 1""",(area_id,at,source)).fetchone()
                areas=records(c.execute("SELECT * FROM areas"))
                garments=records(c.execute("SELECT * FROM active_garments"))
                if self.model:
                    for garment in garments:
                        garment["examples"]=[r[0] for r in c.execute(
                            """SELECT ref FROM examples WHERE garment_id=? AND kind='confirmed'
                               AND created_at<=? ORDER BY created_at DESC LIMIT 2""",(garment["id"],at))]
                # Exclude later sightings when a camera submits a delayed event.
                pending=[decoded(r,"proposal") for r in c.execute("""SELECT r.*,c.area_id,c.captured_at
                         FROM reviews r JOIN captures c ON r.capture_id=c.id
                         WHERE r.status='pending' AND c.captured_at<=?""",(at,))]
                paths=[self._write_image(b) for b in data]
                c.execute("INSERT INTO captures VALUES(?,?,?,?,?,?,?)",(capture_id,area_id,source,at,digest,dump(paths),"processing"))
            try:
                if fixture is not None: proposals=fixture
                elif self.model:
                    context=dict(area)
                    if source=="motion": context["sequence"]="motion"
                    proposals=self.model.analyze([self.store.root/p for p in paths],
                        [self.store.root/p for p in json.loads(prior["frames"])[-1:]] if prior else [],
                        garments,pending,context,areas,self.store.root)
                else:
                    # Rank local candidates without changing inventory until the user confirms.
                    # A paired camera may see an item previously observed by another camera.
                    paths,proposals=self._local_review(paths,prior,"auto" if source=="motion" else area_id,at)
                with self.store.tx() as c:
                    self._apply(c,capture_id,area_id,at,paths,proposals,fixture is not None,source)
                    c.execute("UPDATE captures SET status='processed' WHERE id=?",(capture_id,))
            except Exception as exc:
                with self.store.tx() as c:
                    c.execute("UPDATE captures SET status='failed' WHERE id=?",(capture_id,))
                if source=="motion": raise MotionProcessingError() from exc
                raise
        return {"id":capture_id,"status":"processed","duplicate":False}

    def _crop(self,paths,p):
        path=paths[p.frame]
        if p.bbox is None: return path
        with Image.open(self.store.root/path) as im:
            x1,y1,x2,y2=p.bbox
            coords=(int(x1*im.width/1000),int(y1*im.height/1000),max(1,int(x2*im.width/1000)),max(1,int(y2*im.height/1000)))
            if coords[2]<=coords[0] or coords[3]<=coords[1]: raise ValueError("empty crop")
            out=io.BytesIO(); im.crop(coords).save(out,"JPEG",quality=88)
        return self._write_image(out.getvalue())

    def _event(self,c,g,action,at,reason,capture_id=None):
        c.execute("INSERT INTO events VALUES(?,?,?,?,?,?)",(uid(),capture_id,g,action,at,reason))

    def _transition(self,c,g,action,area,at,reason,capture_id=None,ref=None):
        row=c.execute("SELECT * FROM active_garments WHERE id=?",(g,)).fetchone()
        if not row: raise ValueError("unknown garment")
        if at<row["updated_at"]: return False
        # Repeated observations update last_seen without generating duplicate inventory events.
        if action=="present":
            changed=row["availability"]!="available" or row["area_id"]!=area
            c.execute("UPDATE garments SET availability='available',area_id=?,last_area_id=?,last_seen=?,updated_at=? WHERE id=?",(area,area,at,at,g))
        elif action=="remove":
            if area is not None and row["area_id"]!=area and row["availability"]!="out": return False
            changed=row["availability"]!="out"
            c.execute("UPDATE garments SET availability='out',area_id=NULL,updated_at=? WHERE id=?",(at,g))
        elif action=="uncertain":
            changed=row["availability"]!="uncertain"
            c.execute("UPDATE garments SET availability='uncertain',area_id=NULL,updated_at=? WHERE id=?",(at,g))
        else: raise ValueError("bad transition")
        if changed: self._event(c,g,action,at,reason,capture_id)
        return changed

    def _new(self,c,category,color,pattern,area,at,ref,capture_id):
        g=uid()
        c.execute("INSERT INTO garments VALUES(?,?,?,?,?,?,?,?,?,?)",(g,category,color or "unknown",pattern or "unknown","available",area,area,at,at,ref))
        self._event(c,g,"add",at,"new garment",capture_id)
        return g

    def _review(self,c,capture_id,p,ref):
        # Deduplicate unresolved sightings with identical evidence/candidates, keeping original selection time.
        for r in c.execute("""SELECT r.*,c.captured_at AS old_at,cur.captured_at AS new_at
                FROM reviews r JOIN captures c ON r.capture_id=c.id
                JOIN captures cur ON cur.id=? AND cur.area_id=c.area_id AND cur.source=c.source
                WHERE r.status='pending' AND r.ref=?""",(capture_id,ref)):
            old=json.loads(r["proposal"])
            if p.action==old["action"] and p.garment_id==old["garment_id"] and set(p.candidates)==set(old["candidates"]):
                # The same earlier crop can lead to different settled scenes.
                if p.bbox and p.action=="review":
                    frames=c.execute("SELECT DISTINCT json_extract(frames,'$[#-1]') FROM captures WHERE id IN (?,?)",
                                     (capture_id,r["capture_id"])).fetchall()
                    if len(frames)>1: continue
                # A rescan can confirm a pending sighting. Never redate an outfit selection.
                if p.action in {"review","present","add"} and r["new_at"]>r["old_at"]:
                    c.execute("UPDATE reviews SET capture_id=?,proposal=? WHERE id=?",(capture_id,p.model_dump_json(),r["id"]))
                return r["id"]
        i=uid(); c.execute("INSERT INTO reviews VALUES(?,?,?,?,?)",(i,capture_id,p.model_dump_json(),ref,"pending"))
        return i

    def _remember_scene(self,c,g,at,proposal):
        hint=scene_hint(proposal)
        if hint:
            # Multi-camera events carry storage observations even on legacy paired areas.
            c.execute("""INSERT OR REPLACE INTO scene_hints SELECT id,?,? FROM garments
                         WHERE id=? AND updated_at=? AND (area_id='auto' OR ?)""",(at,hint,g,at,"storage" in proposal))

    def _suggest(self,c,ids,at,kind,review_ids=()):
        i=uid()
        c.execute("INSERT INTO suggestions VALUES(?,?,?,?,?,?,0)",(i,now(),at,dump(list(dict.fromkeys(ids))),kind,dump(list(review_ids))))
        return i

    def _apply(self,c,cap,area,at,paths,proposals,fixture=False,source="phone"):
        if len(proposals)>40: raise ValueError("too many proposals")
        known={r["id"]:dict(r) for r in c.execute("SELECT * FROM active_garments")}
        visible={r["id"] for r in c.execute("SELECT id FROM areas WHERE visible=1")}
        # Validate complete model output before applying any state change.
        for p in proposals:
            if p.frame>=len(paths) or any(x not in known for x in p.candidates) or (p.garment_id and p.garment_id not in known):
                raise ValueError("invalid model reference")
            if p.destination_area_id and (p.action not in {"add","present"} or (p.destination_area_id!=area and (source!="camera" or p.destination_area_id not in visible))):
                raise ValueError("invalid destination area")
        claimed=[p.garment_id for p in proposals if p.garment_id and p.action in {"present","remove"}]
        conflicts={g for g in claimed if claimed.count(g)>1}
        stale=c.execute("SELECT 1 FROM captures WHERE area_id=? AND captured_at>? AND status='processed'",(area,at)).fetchone()
        threshold=0.9 if fixture else self.threshold
        removed=[]; unresolved=[]
        for p in proposals:
            ref=self._crop(paths,p)
            if (area=="auto" or source=="motion") and (hint:=scene_hint(p.model_dump())):
                p=p.model_copy(update={"reason":f"View: {hint}. {p.reason}"})
            clear=threshold is not None and p.confidence>=threshold and not stale and p.garment_id not in conflicts
            if source=="motion":
                # The baseline is historical. Only a middle view can show a removal,
                # and only the settled view can establish the new contents of this area.
                if p.action=="remove":
                    clear=clear and len(paths)==3 and p.frame==1 and paths[1] not in (paths[0],paths[2])
                else:
                    clear=clear and p.frame==len(paths)-1
            # Legacy single snapshots are not automatic removal evidence.
            if source=="camera" and p.action=="remove" and not fixture:
                clear=False
            if p.garment_id and at<known[p.garment_id]["updated_at"]: clear=False
            dest=p.destination_area_id or area
            if dest!=area and c.execute("SELECT 1 FROM captures WHERE area_id=? AND captured_at>? AND status='processed'",(dest,at)).fetchone(): clear=False
            if p.action=="add" and clear and p.evidence=="distinct_new" and p.category and p.bbox and not p.candidates and not p.garment_id:
                if not c.execute("SELECT 1 FROM active_garments WHERE ref=?",(ref,)).fetchone():
                    g=self._new(c,p.category,p.color,p.pattern,dest,at,ref,cap)
                    self._remember_scene(c,g,at,p.model_dump())
                    continue
            if p.action=="present" and clear and p.evidence=="visible_in_storage" and p.garment_id and p.bbox and not (set(p.candidates)-{p.garment_id}):
                self._transition(c,p.garment_id,"present",dest,at,p.reason,cap)
                self._remember_scene(c,p.garment_id,at,p.model_dump())
                # Unambiguous later view resolves single-ID return/presence reviews only.
                for r in c.execute("""SELECT r.* FROM reviews r JOIN captures c ON r.capture_id=c.id
                          WHERE r.status='pending' AND c.area_id=? AND c.captured_at<=?""",(dest,at)).fetchall():
                    old=json.loads(r["proposal"])
                    if old["action"] in {"present","review"} and old["garment_id"]==p.garment_id and not (set(old["candidates"])-{p.garment_id}):
                        c.execute("UPDATE reviews SET status='resolved' WHERE id=?",(r["id"],))
                continue
            if p.action=="remove" and clear and p.evidence=="observed_removal" and p.garment_id and not (set(p.candidates)-{p.garment_id}) and known[p.garment_id]["area_id"]==area:
                if self._transition(c,p.garment_id,"remove",area,at,p.reason,cap): removed.append(p.garment_id)
                continue
            if p.action=="count" and clear and p.evidence=="confirmed_count" and p.count is not None and len(p.candidates)>1 and all((known[g]["area_id"]==area or (known[g]["area_id"] is None and known[g]["last_area_id"]==area)) and at>=known[g]["updated_at"] for g in p.candidates):
                for g in p.candidates: self._transition(c,g,"uncertain",area,at,p.reason,cap)
            review=self._review(c,cap,p,ref)
            if p.action in {"remove","count"}: unresolved.append(review)
        if removed or unresolved: self._suggest(c,removed,at,"selection",unresolved)

    def resolve(self,i,r):
        with self.lock,self.store.tx() as c:
            review=c.execute("SELECT r.*,c.area_id,c.captured_at FROM reviews r JOIN captures c ON c.id=r.capture_id WHERE r.id=? AND r.status='pending'",(i,)).fetchone()
            if not review: raise ValueError("review not pending")
            p=json.loads(review["proposal"]); at=review["captured_at"]
            if r.learn:
                if r.action not in {"present","remove"} or p["action"]=="count" or p["evidence"]=="absence":
                    raise ValueError("Only learn from a confirmed visible item")
                item=c.execute("SELECT updated_at FROM active_garments WHERE id=?",(r.garment_id,)).fetchone()
                if not item or item["updated_at"]>at:
                    raise ValueError("Rescan before learning from an older view")
                with Image.open(self.store.root/review["ref"]) as view:
                    features=signature(view)
                c.execute("DELETE FROM examples WHERE kind='confirmed' AND ref=?",(review["ref"],))
                c.execute("INSERT OR IGNORE INTO examples VALUES(?,?,?,?,?)",
                          (r.garment_id,review["ref"],dump(features),now(),"confirmed"))
            if r.action=="add":
                category=r.category or p["category"]
                if not category: raise ValueError("category required")
                if c.execute("SELECT 1 FROM captures WHERE area_id=? AND captured_at>? AND status='processed'",(review["area_id"],at)).fetchone():
                    raise ValueError("older sighting: scan again before enrolling")
                g=self._new(c,category,r.color or p["color"],r.pattern or p["pattern"],review["area_id"],at,review["ref"],review["capture_id"])
                self._remember_scene(c,g,at,p)
            elif r.action in {"present","remove"}:
                if not r.garment_id: raise ValueError("garment ID required")
                if p["action"]=="count" and r.garment_id not in p["candidates"]:
                    raise ValueError("select a garment in this group")
                # A confirmed group count does not identify all its members.
                self._transition(c,r.garment_id,r.action,p.get("destination_area_id") or review["area_id"] if r.action=="present" else None,at,"user review",review["capture_id"])
                if r.action=="present": self._remember_scene(c,r.garment_id,at,p)
                if p["action"]=="count" and len(p["candidates"])>1:
                    p["candidates"].remove(r.garment_id)
                    if p["count"] is not None:
                        if r.action=="present": p["count"]-=1
                        if not 0<=p["count"]<=len(p["candidates"]): p["count"]=None
                    c.execute("UPDATE reviews SET proposal=? WHERE id=?",(dump(p),i))
                    return
            c.execute("UPDATE reviews SET status=? WHERE id=?",("dismissed" if r.action=="dismiss" else "resolved",i))

    def put_away(self,g,area,at):
        with self.lock,self.store.tx() as c:
            if not c.execute("SELECT 1 FROM areas WHERE id=?",(area,)).fetchone(): raise ValueError("unknown area")
            self._transition(c,g,"present",area,at,"user put away")

    def _outfit(self,c,ids,require_slots=True):
        if len(ids)!=len(set(ids)) or not ids: raise ValueError("invalid outfit IDs")
        garments=[]
        for g in ids:
            row=c.execute("SELECT * FROM active_garments WHERE id=?",(g,)).fetchone()
            if not row: raise ValueError("unknown garment")
            garments.append(dict(row))
        if require_slots and (sum(g["category"] in TOP for g in garments)!=1 or sum(g["category"] in BOTTOM for g in garments)!=1 or sum(g["category"]=="jacket" for g in garments)>1 or any(g["category"] not in TOP|BOTTOM|{"jacket"} for g in garments)):
            raise ValueError("choose one top, one bottom and optional jacket")
        return garments

    def recommend(self,occasion):
        with self.store.tx() as c:
            available=records(c.execute("SELECT * FROM active_garments WHERE availability='available' ORDER BY id"))
        tops=[g for g in available if g["category"] in TOP]; bottoms=[g for g in available if g["category"] in BOTTOM]
        jackets=[g for g in available if g["category"]=="jacket"]
        candidates=[]
        neutrals={"black","white","grey","gray","navy","beige","brown"}
        for items in itertools.product(tops,bottoms,[None]+jackets):
            items=[g for g in items if g]
            score=sum(g["color"].lower() in neutrals for g in items)/len(items)
            candidates.append({"ids":[g["id"] for g in items],"items":[{k:g[k] for k in ("category","color","pattern")} for g in items],"score":score})
            if len(candidates)>=1000: break
        candidates=sorted(candidates,key=lambda x:-x["score"])[:20]
        for i,can in enumerate(candidates): can["candidate_id"]=i
        ranked=[]
        if self.model and candidates:
            try:
                ranks=self.model.rank(candidates,occasion)
                seen=set()
                for rank in ranks:
                    i=rank["candidate_id"]
                    if type(i) is not int or i not in range(len(candidates)) or i in seen or not isinstance(rank["reason"],str): raise ValueError("invalid ranking")
                    seen.add(i); ranked.append({**candidates[i],"reason":rank["reason"][:300]})
            except Exception: ranked=[]
        if not ranked: ranked=[{**can,"reason":"Local neutral-colour compatibility baseline."} for can in candidates]
        out=[]
        with self.lock,self.store.tx() as c:
            for can in ranked:
                if len(out)>=3: break
                if any(not c.execute("SELECT 1 FROM active_garments WHERE id=?",(g,)).fetchone() for g in can["ids"]): continue
                if any(g["availability"]!="available" for g in self._outfit(c,can["ids"])): continue
                i=self._suggest(c,can["ids"],now(),"recommendation")
                out.append({"id":i,**can})
        return out

    def favorite(self,f):
        with self.store.tx() as c:
            self._outfit(c,f.garment_ids)
            i=uid(); c.execute("INSERT INTO favorites VALUES(?,?,?)",(i,f.name,dump(f.garment_ids))); return i

    def plan(self,p):
        day=date.fromisoformat(p.date).isoformat()
        with self.store.tx() as c:
            f=c.execute("SELECT * FROM favorites WHERE id=?",(p.favorite_id,)).fetchone()
            if not f: raise ValueError("unknown favorite")
            ids=p.garment_ids if p.garment_ids is not None else json.loads(f["ids"])
            self._outfit(c,ids)
            i=uid(); c.execute("INSERT INTO plans VALUES(?,?,?,?) ON CONFLICT(date,favorite_id) DO UPDATE SET ids=excluded.ids",(i,day,p.favorite_id,dump(ids)))

    def wear(self,w):
        at=timestamp(w.worn_at.isoformat())
        if datetime.fromisoformat(at)>datetime.now(timezone.utc)+timedelta(minutes=5): raise ValueError("wear cannot be in future")
        with self.lock,self.store.tx() as c:
            self._outfit(c,w.garment_ids,require_slots=False)
            s=None
            if w.suggestion_id:
                s=c.execute("SELECT * FROM suggestions WHERE id=? AND confirmed=0",(w.suggestion_id,)).fetchone()
                if not s: raise ValueError("suggestion not open")
            if s and s["kind"]=="selection":
                # Preserve chronology of the original camera selection and later returns.
                at=s["selection_at"]
            for i in w.removal_review_ids:
                r=c.execute("SELECT * FROM reviews WHERE id=? AND status='pending'",(i,)).fetchone()
                if not r or not s or i not in json.loads(s["review_ids"]): raise ValueError("invalid removal review")
                p=json.loads(r["proposal"]); eligible=set(p["candidates"])|({p["garment_id"]} if p["garment_id"] else set())
                if not eligible.intersection(w.garment_ids): raise ValueError("selected outfit must resolve a candidate")
                # Keep ambiguous group open until all identities are explicitly resolved.
                if p["action"]!="count": c.execute("UPDATE reviews SET status='resolved' WHERE id=?",(i,))
            for g in w.garment_ids: self._transition(c,g,"remove",None,at,"confirmed wear")
            i=uid(); c.execute("INSERT INTO history VALUES(?,?,?,?)",(i,at,dump(w.garment_ids),w.suggestion_id))
            if s: c.execute("UPDATE suggestions SET confirmed=1 WHERE id=?",(w.suggestion_id,))
            return i
