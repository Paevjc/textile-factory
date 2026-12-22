(() => {
"use strict";
const $=s=>document.querySelector(s), panel=$("#panel"),nav=document.querySelectorAll("#nav button");
const E=(tag,text="",cls="")=>{const n=document.createElement(tag); n.textContent=text;n.className=cls;return n};
 let state,health,tab=globalThis.location?.hash==="#removal-test"?"scan":"outfit";
 const slots=[["Layers",new Set(["jacket"])],["Tops",new Set(["shirt","t-shirt","polo","sweater"])],["Bottoms",new Set(["trousers","jeans","shorts"])]];
 const look=[undefined,undefined,undefined];
 let cleanupUpload;
let cameraCleanup=null,cameraAddress="",cameraModel="";
let refreshInventory=null;
const wardrobeTab=[...nav].find(b=>b.dataset.tab==="catalog");
const msg=(text,ok=false)=>{const n=$("#message");n.textContent=text;n.className=ok?"success":""};
// Camera pairing uses a bodyless POST. Keep ordinary reads as GETs.
async function api(url,data,method=data===undefined?"GET":"POST"){
 const opt=data===undefined?{method,cache:"no-store"}:{method,body:data instanceof FormData?data:JSON.stringify(data),headers:data instanceof FormData?{}:{"content-type":"application/json"}};
 const res=await fetch(url,opt), body=await res.json();if(!res.ok)throw Error(typeof body.detail==="string"?body.detail:JSON.stringify(body.detail));return body;
}
const run=fn=>async()=>{try{msg("");await fn();await refresh();msg("Updated.",true)}catch(e){msg(e.message)}};
function button(text,fn,cls=""){let b=E("button",text,cls);b.type="button";b.onclick=run(fn);return b}
function select(items,selected="",placeholder="Select…"){const n=E("select");n.append(new Option(placeholder,""));for(const [id,label] of items)n.append(new Option(label,id));n.value=selected;return n}
function label(text,node){let l=E("label",text);l.append(node);return l}
function input(type,value=""){let n=E("input");n.type=type;n.value=value;return n}
const garments=()=>state.garments, garment=id=>garments().find(g=>g.id===id), name=g=>g?g.color+" "+g.category:"Unknown";
 function photo(g,real=false){const a=E("article");if(g?.ref){const im=E("img");im.src="/"+(real?g.ref:g.art||g.ref);im.alt=name(g);im.loading="lazy";a.append(im)}a.append(E("h3",name(g)),E("p",g?.availability==="available"?"Available":g?.availability==="deleted"?"Archived":"Unavailable",g?.availability==="available"?"ok":"warn"));return a}
function preview(ids){const grid=E("div","","preview");ids.filter(Boolean).forEach(id=>grid.append(photo(garment(id)||state.archived_garments?.find(g=>g.id===id))));return grid}
function trackingDetails(result,card){
 if(Number.isFinite(result.identity_confidence)&&Number.isFinite(result.change_confidence)){
   card.append(E("p","Garment match: "+Math.round(result.identity_confidence*100)+"% · Change evidence: "+Math.round(result.change_confidence*100)+"%","muted"))
 }else if(Number.isFinite(result.confidence)){
   card.append(E("p","Model score · "+Math.round(result.confidence*100)+"%","muted"))
 }
 if(result.model_reason)card.append(E("p","Vision: "+result.model_reason,"muted"))
}
// A proposed identity is only a suggestion. Show the reference and the precise
// inventory action before the user confirms, even after a page reload.
function trackingReview(review,makeButton=button,inline=false){
 const card=E("article","","tracking-review"),controls=E("div","","row"),reference=E("img");
 const candidates=review.candidates.map(garment).filter(g=>g&&["available","out"].includes(g.availability));
 const choices=candidates.map(g=>[g.id,name(g)+(g.availability==="available"?" · Available":" · Unavailable")]);
 const suggestion=candidates.find(g=>g.id===review.garment_id);
 const choice=select(choices,suggestion?.id||"","Choose a garment");
 const resolve=(action,id)=>api("/api/live-camera/tracking/reviews/"+review.event_id,{action,garment_id:id});
 const confirmChange=makeButton("",()=>{
   const g=garment(choice.value);
   return resolve(g.availability==="available"?"remove":"return",g.id)
 },"primary");
 function updateChoice(){
   const g=garment(choice.value);
   confirmChange.disabled=!g;
   confirmChange.textContent=!g?"Confirm change":g.availability==="available"?"Confirm removal":"Confirm return";
   reference.hidden=!g?.ref;
   if(g?.ref){reference.src="/"+g.ref;reference.alt="Front photo of "+name(g)}
 }
 choice.onchange=updateChoice;updateChoice();
 const title=review.action==="remove"?"Possible removal":review.action==="return"?"Possible return":"Unclear change";
 controls.append(reference,label("Garment",choice),confirmChange,makeButton("Dismiss",()=>resolve("dismiss",null)));
 if(inline)return controls;
 card.append(E("h3",title+" · "+new Date(review.captured_at).toLocaleString()),E("p",review.reason,"muted"));
 trackingDetails(review,card);card.append(controls);
 return card
}
function catalog(){
 refreshInventory=render;
 if(state.tracking_reviews?.length){
   panel.append(E("h2","Pending changes"));
   for(const review of state.tracking_reviews)panel.append(trackingReview(review))
 }
 panel.append(E("h2","Wardrobe catalog"));const grid=E("div","","grid");
 garments().forEach(g=>{
  const a=photo(g);
  if(g.scene_hint)a.append(E("p","Last scan: "+g.scene_hint,"muted"));
  a.append(E("p","Last seen: "+(g.last_seen?new Date(g.last_seen).toLocaleString():"Unknown"),"muted"));
  a.append(button(g.availability==="available"?"Mark unavailable":"Mark available",()=>{
    const data=new FormData();data.append("available",String(g.availability!=="available"));
    return api("/api/garments/"+g.id+"/availability",data)
  }));
  const extra=E("details"),file=input("file");
  file.accept="image/jpeg,image/png,image/webp";
  const addView=button("Save reference photo",()=>{
    if(!file.files?.length)throw Error("Choose a photo of this garment.");
    const data=new FormData();data.append("photo",file.files[0]);
    return api("/api/garments/"+g.id+"/tracking-reference",data)
  });
  extra.append(E("summary","Add hanging / side reference"),E("p","Upload a close-up of this exact garment as seen on the rail. Saved locally; may be sent during armed cloud tracking.","muted"),
    label("Alternate photo",file),addView);
  if(g.learned)extra.append(E("p",g.learned+" confirmed alternate view(s)","muted"));
  a.append(extra);
  a.append(action("Delete",()=>{
   if(!confirm(`Delete ${name(g)} from your wardrobe? Past outfit records will be kept.`))return;
   run(()=>api("/api/garments/"+g.id,{},"DELETE"))()
  },"danger"));
  grid.append(a)
 });
 panel.append(grid);if(!garments().length){
   panel.append(E("p","Add clothes or load the five approved reference shirts."));
   panel.append(button("Load reference shirts",()=>api("/api/garments/import-references",{}),"primary"));
   if(health.mode==="offline")panel.append(button("Load synthetic test shirts",()=>api("/api/demo/test-shirts",{})))
 }
}
// The server samples the existing MJPEG stream; the browser never sends preview frames.
function cameraPanel(){
 const section=E("article","","camera-panel");
 section.append(E("h2","Live wardrobe camera"),E("p","Connect the camera, keep the view steady, then start tracking.","muted"));
 const address=input("text",cameraAddress);address.placeholder="192.168.x.x";address.autocomplete="off";address.setAttribute("aria-label","Camera IPv4 address");
 const controls=E("div","","row"),actions=E("div","","row"),status=E("p","Checking camera…","muted"),viewport=E("div","","camera-viewport");
 status.setAttribute("role","status");status.setAttribute("aria-live","polite");
 const placeholder=E("p","Connect your camera to start the live preview.","camera-placeholder"),image=E("img");
 image.alt="Live wardrobe camera feed";image.hidden=true;viewport.append(placeholder,image);
 const tracking=E("p","Tracking stopped","muted"),eventResult=E("div","","tracking-result"),frames=E("div","","preview tracking-frames");
 tracking.setAttribute("role","status");
 const metrics=E("p","","muted"),pending=E("p","","warn");
 pending.setAttribute("role","status");
 // Model selection lasts only in this browser page. Other cloud features use the server default.
 const model=E("select"),models=[...new Set([health.model,"gpt-6.2-sol","gpt-6.3-astra"].filter(Boolean))];
 for(const id of models)model.append(new Option(id,id));
 model.value=models.includes(cameraModel)?cameraModel:models[0];
 model.onchange=()=>{cameraModel=model.value};
 // Keep the server cutoff exactly, even when it falls between the presets.
 const confidence=E("select"),configured=health.track_confidence??.85;
 const levels=new Set([.8,.85,.9,.95,configured]);
 const percent=value=>value.toLocaleString("en-US",{style:"percent",maximumFractionDigits:6});
 for(const value of [...levels].sort((a,b)=>a-b))confidence.append(new Option(percent(value),String(value)));
 confidence.value=String(configured);
 function showPending(){
   pending.hidden=!state.tracking_reviews?.length;
   pending.textContent=pending.hidden?"":"Check pending changes in Wardrobe or confirm the latest match here. Opening Wardrobe stops tracking."
 }
 showPending();
 let mounted=true,busy=false,previewing=false,info=null,trackInfo=null,polling=false,eventId=null,lastResult=null;
 function localButton(text,fn,cls=""){const b=E("button",text,cls);b.type="button";b.onclick=async()=>{
   if(busy||!mounted)return;busy=true;syncButtons();msg("");
   try{await fn();if(mounted)await poll()}
   catch(err){if(mounted)msg(err.message)}
   finally{busy=false;if(mounted)syncButtons()}
 };return b}
 function stopImage(){previewing=false;image.removeAttribute("src");image.hidden=true;placeholder.hidden=false}
 function startImage(){if(!mounted)return;previewing=true;placeholder.hidden=true;image.hidden=false;image.src="/api/live-camera/stream?t="+Date.now()}
 image.onerror=()=>{if(mounted&&previewing){stopImage();status.textContent="Preview failed. Check the camera IP, port 81 and other viewers.";status.className="warn"}};
 const connect=localButton("Connect & preview",async()=>{
   cameraAddress=address.value.trim();
   if(!cameraAddress)throw Error("Enter the camera IPv4 address.");
   stopImage();info=await api("/api/live-camera/connect",{ip:cameraAddress});startImage()
 },"primary");
 const start=localButton("Start preview",async()=>startImage());
 const stop=localButton("Stop preview",async()=>{stopImage();info=await api("/api/live-camera/stop",{})});
 const disconnect=localButton("Disconnect",async()=>{stopImage();info=await api("/api/live-camera/disconnect",{});cameraAddress="";address.value=""});
 // A fresh baseline retires the previous comparison but keeps pending reviews.
 function clearEvent(){
   eventId=null;lastResult=null;frames.replaceChildren();eventResult.replaceChildren()
 }
 const arm=localButton("Start tracking",async()=>{
   const selected=model.value,cutoff=Number(confidence.value);
   if(!window.confirm("Start tracking with "+selected+"? Each settled change sends before and after photos, optional movement and changed-region close-ups, and garment references including up to three alternate views. Visible removals and returns update availability only when both the garment match and change evidence score at least "+percent(cutoff)+". Uncertain matches wait for confirmation."))return;
   trackInfo=await api("/api/live-camera/tracking/start",{model:selected,confidence:cutoff});clearEvent()
 },"primary");
 const disarm=localButton("Stop tracking",async()=>{trackInfo=await api("/api/live-camera/tracking/stop",{})});
 const retake=localButton("Retake baseline",async()=>{
   trackInfo=await api("/api/live-camera/tracking/baseline",{});clearEvent()
 });
 function syncButtons(){
   const connected=Boolean(info?.connected),streaming=Boolean(info?.streaming),armed=Boolean(trackInfo?.enabled),processing=Boolean(trackInfo?.processing);
   connect.disabled=busy||previewing||streaming||processing;start.disabled=busy||!connected||previewing||streaming||processing;
   stop.disabled=busy||(!previewing&&!streaming);disconnect.disabled=busy||!connected;
   arm.disabled=busy||health.mode!=="cloud"||!info?.frame_ready||armed||processing;
   retake.disabled=busy||!armed||processing||!info?.frame_ready||!trackInfo?.motion?.baseline_ready;
   model.disabled=confidence.disabled=busy||armed||processing;
   if((armed||processing)&&trackInfo.model)model.value=trackInfo.model;
   if((armed||processing)&&trackInfo.confidence!=null)confidence.value=String(trackInfo.confidence);
   showMode(armed||processing?trackInfo.model:health.model);
   disarm.disabled=busy||(!armed&&!processing);address.disabled=busy||previewing||streaming;
 }
 async function poll(){
   if(!mounted||polling)return;
   polling=true;
   try{
     // A delayed poll must not restore stale frames after a manual retake.
     const previous=trackInfo;
     const [next,track]=await Promise.all([api("/api/live-camera/status"),api("/api/live-camera/tracking")]);
     if(!mounted||previous!==trackInfo)return;info=next;trackInfo=track;
     status.textContent=info.error||(!info.connected?"Disconnected":info.streaming?(info.frame_ready?"Live · last frame "+new Date(info.last_frame_at).toLocaleTimeString():"Waiting for a fresh frame…"):"Camera connected · preview stopped");
     status.className=info.error?"warn":info.frame_ready?"ok":"muted";
     tracking.textContent=track.message;tracking.className=track.enabled?"ok":"muted";
     const motion=track.motion;
     metrics.textContent=track.enabled?(motion?.baseline_ready?"Baseline locked":"Acquiring baseline"):"";
     if(track.enabled&&motion?.change_percent!=null&&!track.processing)
       metrics.textContent+=" · Image change: "+motion.raw_change_percent+"% raw / "+motion.change_percent+"% after shake correction · Stable: "+motion.stable_seconds+" s · Motion: "+motion.movement_seconds+" s";

     if(!track.event_id&&eventId)clearEvent();
     if(track.event_id&&track.event_id!==eventId){
       eventId=track.event_id;lastResult=null;eventResult.replaceChildren();frames.replaceChildren();
       // The last event's before photo can differ from the locked session baseline.
       const titles=track.frame_count===3?["Before","Movement","Settled change"]:["Before","Settled change"];
       titles.forEach((title,i)=>{
         const card=E("article"),im=E("img");im.alt=title+" event frame";
         im.src="/api/live-camera/tracking/frame/"+eventId+"/"+i;card.append(E("h3",title),im);frames.append(card)
       })
     }
     if(track.result&&lastResult!==track.result.status){
       const result=track.result,changed=["removed","returned"].includes(result.status);
       // An earlier queued event may have finished between polls. Refresh even
       // when this comparison had no match so pending reviews remain visible.
       const nextState=await api("/api/state");if(!mounted||track!==trackInfo)return;setState(nextState);showPending();
       lastResult=result.status;
       eventResult.replaceChildren(E("p",result.reason,changed?"ok":"muted"));
       trackingDetails(result,eventResult);
       const g=garment(result.garment_id);
       if(changed&&g)eventResult.append(photo(g,true));
       // Show the catalog photo beside the camera evidence without applying a guess.
       const awaiting=state.tracking_reviews?.find(r=>r.event_id===eventId);
       if(result.status==="review"&&awaiting){
         if(g)eventResult.append(E("h3","Suggested match"),photo(g,true));
         eventResult.append(trackingReview(awaiting,localButton,true),
           action("Review in Wardrobe",()=>openTab("catalog")))
       }
     }
     syncButtons()
   }catch(err){if(mounted){status.textContent="Camera status unavailable: "+err.message;status.className="warn"}}
   finally{polling=false}
 }
 controls.append(label("Camera IPv4",address),connect);actions.append(start,stop,disconnect);
 const trackingControls=E("div","","row");
 if(health.mode==="cloud")trackingControls.append(label("Tracking model",model),label("Auto-update confidence",confidence));
 trackingControls.append(arm,disarm,retake);
 section.append(controls,status,viewport,actions,E("h2","Automatic wardrobe tracking"),
   E("p",health.mode==="cloud"?"Hold still to lock one baseline for this session. Retake it if you move the camera. For visible changes to known garments, both match and change scores must meet the cutoff. Camera stabilization is separate. Up to "+health.track_limit+" checks per hour.":"Preview works offline. Enable cloud mode to identify removals and returns.","muted"),
   trackingControls,tracking,metrics,frames,eventResult,pending);
 panel.append(section);syncButtons();poll();
 const timer=setInterval(poll,1000);
 return ()=>{mounted=false;clearInterval(timer);stopImage();showMode();api("/api/live-camera/tracking/stop",{}).catch(()=>{})};
}
function scan(){cameraCleanup=cameraPanel()}
// Keep the review count visible without interrupting the live preview.
function setState(next){
 state=next;
 const count=state.tracking_reviews?.length||0;
 wardrobeTab.textContent=count?"Wardrobe ("+count+")":"Wardrobe"
}
// Fetch current inventory on entry; late responses cannot replace a newer view.
async function openTab(target){
 tab=target;
 const pending=E("p","Loading wardrobe…","muted");
 render(()=>panel.append(pending));
 try{
   const next=await api("/api/state");
   if(panel.children[0]!==pending)return;
   setState(next);render();
 }catch(err){pending.textContent="Unable to load the wardrobe. "+err.message;pending.className="warn"}
}
 function action(text,fn,cls=""){
  const node=E("button",text,cls);node.type="button";node.onclick=fn;return node
 }
 function enroll(initial="shirt"){
  tab="add";render();
  const form=E("div","","enroll"),fields=E("div"),photo=input("file"),colour=input("text");
  photo.accept="image/jpeg,image/png,image/webp";
  colour.placeholder="Optional colour name";colour.maxLength=50;
  const category=select([...slots.flatMap(([,types])=>[...types]),"other"].map(x=>[x,x]),initial);
  const tolerance=input("range","38");tolerance.min="0";tolerance.max="180";
  const art=E("img"),hint=E("p","One front photo · JPEG, PNG or WebP, up to 6 MB"),stage=E("div","","stage");
  art.alt="Illustrated garment preview";art.hidden=true;stage.append(art,hint);
  let url,version=0;
  cleanupUpload=()=>{version++;if(url)URL.revokeObjectURL(url)};
  function data(){
   const f=new FormData();f.append("photo",photo.files[0]);f.append("tolerance",tolerance.value);
   f.append("category",category.value);f.append("color",colour.value);return f
  }
  async function draw(){
   const ticket=++version;save.disabled=true;art.hidden=true;
   if(!photo.files.length){hint.textContent="Choose a front photo";return}
   if(photo.files[0].size>6*1024*1024){hint.textContent="Choose a photo under 6 MB";return}
   hint.textContent="Tracing the silhouette…";
   try{
    const res=await fetch("/api/garments/preview",{method:"POST",body:data()});
    if(!res.ok)throw Error((await res.json()).detail);
    const blob=await res.blob();if(version!==ticket)return;
    if(url)URL.revokeObjectURL(url);url=URL.createObjectURL(blob);
    art.src=url;art.hidden=false;hint.textContent="";save.disabled=false
   }catch(e){if(version===ticket)hint.textContent=e.message}
  }
  const save=action("Add to wardrobe",async()=>{
   const ticket=version,kind=category.value;save.disabled=true;
   try{
    const item=await api("/api/garments",data());
    if(version===ticket){
     const index=slots.findIndex(([,k])=>k.has(kind));
     if(index>=0)look[index]=item.id;
     tab=index<0?"catalog":"outfit"
    }
    await refresh();msg("Added to your wardrobe.",true)
   }catch(e){msg(e.message);save.disabled=false}
  },"primary");
  save.disabled=true;photo.onchange=tolerance.onchange=draw;
  tolerance.oninput=()=>{version++;save.disabled=true};
  fields.append(E("h2","Add clothes"),E("p","Lay one garment flat on a contrasting plain background. Leave space around all edges. No side photo needed."),
   label("Front photo",photo),label("Background removal · 0 keeps the whole frame",tolerance),
   label("Type",category),label("Colour",colour),
   E("p","The illustration is for display. A resized front photo stays on this device for matching. Cloud scans also share references when enabled.","muted"),
   save,action("Cancel",()=>{tab="outfit";render()}));
  form.append(stage,fields);panel.append(form)
 }
 function outfit(){
  panel.append(E("h2","Put a look together.","headline"));
  const rack=E("div","","rack"),controls=E("div","","actions"),n=input("text"),occasion=input("text","casual");
  const availableChoices=()=>slots.map(([,types],i)=>{
   const ids=garments().filter(g=>types.has(g.category)&&g.availability==="available").map(g=>g.id);
   if(i===0)ids.push("");
   if(!ids.includes(look[i]))look[i]=ids[0];
   return ids
  });
  let choices;
  const save=button("Save favorite",()=>api("/api/favorites",{name:n.value.trim()||"Look "+(state.favorites.length+1),garment_ids:look.filter(Boolean)}),"primary");
  function update(){
   rack.replaceChildren();
   slots.forEach(([title,types],i)=>{
    const ids=choices[i],g=garment(look[i]),slot=E("section"),strip=E("div","","strip"),palette=E("div","","palette");
    const arrow=dir=>{
     const b=action(dir<0?"‹":"›",()=>{look[i]=ids[(ids.indexOf(look[i])+dir+ids.length)%ids.length];update();rack.children[i].querySelector(dir<0?".prev":".next").focus({preventScroll:true})},dir<0?"prev":"next");
     b.setAttribute("aria-label",(dir<0?"Previous ":"Next ")+title);b.disabled=ids.length<2;return b
    };
    const emptyLayer=i===0&&!g&&garments().length>0;
    const image=emptyLayer?E("span","No layer","blank"):E("img");
    if(!emptyLayer){
     image.alt=g?name(g):"Example "+title;
     image.src=g?.ref?"/"+(g.art||g.ref):`/static/examples.svg#slot${i}`;
     if(!g)image.className="sample"
    }
    strip.append(arrow(-1),image,arrow(1));
    for(const id of ids){
     if(!id&&ids.length===1)continue;
     const item=garment(id),dot=action("",()=>{look[i]=id;update();rack.children[i].querySelector('[aria-pressed=true]').focus({preventScroll:true})},"dot");
     dot.title=item?name(item):"No layer";dot.setAttribute("aria-label",dot.title);
     dot.setAttribute("aria-pressed",String(id===look[i]));
     const swatch=E("span",item?"":"−");
     swatch.style.backgroundColor=item?.swatch||item?.color||"transparent";
     dot.append(swatch);palette.append(dot)
    }
    slot.append(E("small",title),strip);
    if(g)slot.append(E("h3",g.category),E("p",[g.color,g.pattern].filter(x=>x!=="unknown").join(" · "),"muted"));
    else slot.append(action("+ Add "+["layer","top","bottom"][i],()=>enroll([...types][0]),"add-slot"),E("p",i===0?"Optional layer":"No available "+title.toLowerCase(),"muted"));
    slot.append(palette);rack.append(slot)
   });
   save.disabled=!look[1]||!look[2]
  }
  n.placeholder="Name this look";n.setAttribute("aria-label","Favorite name");
  const shuffle=action("↻ Shuffle",()=>{choices.forEach((ids,i)=>{if(ids.length>1)look[i]=ids[(ids.indexOf(look[i])+1+Math.floor(Math.random()*(ids.length-1)))%ids.length]});update()});
  controls.append(shuffle,n,save);
  const recommend=E("details"),results=E("div");
  function useLook(ids){
    slots.forEach(([,types],i)=>{look[i]=ids.find(id=>types.has(garment(id)?.category))||""});update()
  }
  recommend.append(E("summary","Recommend from available wardrobe"),label("Occasion",occasion),action("Generate",async()=>{
    msg("");try{
      // Ignore recommendations generated for an earlier set of available clothes.
      const requested=choices,r=await api("/api/recommend",{occasion:occasion.value});
      if(requested!==choices)return;
      results.replaceChildren();
      if(!r.outfits.length){results.append(E("p","No available top and bottom."));return}
      for(const item of r.outfits){const card=E("article");card.append(preview(item.ids),E("p",item.reason),action("Use this look",()=>useLook(item.ids)));results.append(card)}
    }catch(e){msg(e.message)}
  }),results);
  const favorites=E("details");
  // An analysis can finish after leaving Scan. Keep the name and occasion
  // inputs mounted while replacing only controls that depend on inventory.
  refreshInventory=()=>{
    choices=availableChoices();update();shuffle.disabled=!choices.some(ids=>ids.length>1);
    results.replaceChildren();favorites.replaceChildren(E("summary","Saved looks"));
    for(const f of state.favorites){const valid=f.ids.every(id=>garment(id)?.availability==="available");const card=E("article");card.append(E("h3",f.name),preview(f.ids));const load=action("Use this look",()=>useLook(f.ids));load.disabled=!valid;card.append(load);favorites.append(card)}
  };
  refreshInventory();
  panel.append(rack,controls,recommend,favorites)
 }
function render(view){
 refreshInventory=null;
 if(cleanupUpload){cleanupUpload();cleanupUpload=null}
 if(cameraCleanup){cameraCleanup();cameraCleanup=null}
 panel.replaceChildren();
 nav.forEach(b=>b.classList.toggle("active",b.dataset.tab===tab));
 if(tab==="add")return;
 const draw=view||({catalog,scan,outfit})[tab];draw();
}
// Identify the active tracking model during scans and the default elsewhere.
function showMode(model=health.model){
 $("#mode").textContent=health.mode==="cloud"?"Cloud · "+model:"Local mode"
}
async function loadState(){
 const [next,mode]=await Promise.all([api("/api/state"),api("/health")]);
 health=mode;setState(next);showMode()
}
async function refresh(){await loadState();render()}
$("#add").onclick=()=>{if(state&&tab!=="add"){msg("");enroll()}};
nav.forEach(b=>b.onclick=()=>{
 if(!state){msg("The app is still loading. If this persists, refresh the page.");return}
 if(tab==="scan"&&b.dataset.tab==="scan")return;
 msg("");return openTab(b.dataset.tab);
});

setInterval(async()=>{
 if(!refreshInventory||document.hidden||!state)return;
 const previous=state,refreshView=refreshInventory;
 try{
   const updated=await api("/api/state");
   if(refreshView!==refreshInventory||state!==previous)return;
   // A new review alone updates the badge without disturbing the outfit.
   const availability=s=>JSON.stringify(s.garments.map(g=>[g.id,g.availability,g.updated_at]));
   const changed=availability(updated)!==availability(previous);
   if(!changed&&JSON.stringify(updated.tracking_reviews)===JSON.stringify(previous.tracking_reviews))return;
   setState(updated);
   if(changed||tab==="catalog")refreshView()
 }catch{} // retain last good state during interruptions
},3000);
 refresh()
  .catch(e=>{msg("Unable to load the wardrobe: "+e.message);panel.replaceChildren(E("p","Check the Python server and reload this page."));$("#mode").textContent="Connection error"});
})();
