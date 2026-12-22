(() => {
"use strict";
const $=s=>document.querySelector(s), panel=$("#panel");
const E=(tag,text="",cls="")=>{const n=document.createElement(tag); n.textContent=text;n.className=cls;return n};
function newUuid(){const b=crypto.getRandomValues(new Uint8Array(16));b[6]=(b[6]&15)|64;b[8]=(b[8]&63)|128;const h=Array.from(b,x=>x.toString(16).padStart(2,"0")).join("");return [h.slice(0,8),h.slice(8,12),h.slice(12,16),h.slice(16,20),h.slice(20)].join("-")}
let state,health,tab="catalog",selectedTop="",bottom="",layer="",currentSuggestion=null;
let cameraCleanup=null,cameraAddress="",cameraArea="rail";
const tops=new Set(["shirt","t-shirt","polo","sweater"]),bottoms=new Set(["trousers","jeans","shorts"]);
const msg=(text,ok=false)=>{const n=$("#message");n.textContent=text;n.className=ok?"success":""};
async function api(url,data,method="POST"){
 const opt=data===undefined?{}:{method,body:data instanceof FormData?data:JSON.stringify(data),headers:data instanceof FormData?{}:{"content-type":"application/json"}};
 const res=await fetch(url,opt), body=await res.json();if(!res.ok)throw Error(typeof body.detail==="string"?body.detail:JSON.stringify(body.detail));return body;
}
const run=fn=>async()=>{try{msg("");await fn();await refresh();msg("Updated.",true)}catch(e){msg(e.message)}};
function button(text,fn,cls=""){let b=E("button",text,cls);b.type="button";b.onclick=run(fn);return b}
function select(items,selected="",placeholder="Select…"){const n=E("select");n.append(new Option(placeholder,""));for(const [id,label] of items)n.append(new Option(label,id));n.value=selected;return n}
function label(text,node){let l=E("label",text);l.append(node);return l}
function input(type,value=""){let n=E("input");n.type=type;n.value=value;return n}
const garments=()=>state.garments, garment=id=>garments().find(g=>g.id===id), name=g=>g?g.color+" "+g.category+" ("+g.id.slice(0,6)+")":"Unknown";
const byArea=id=>state.areas.find(a=>a.id===id)?.name||"Unknown area";
const areaSelect=()=>select(state.areas.map(a=>[a.id,a.name]),"rail");
const idSelect=arr=>arr.map(g=>[g.id,name(g)]);
function photo(g){const a=E("article");if(g?.ref){const im=E("img");im.src="/"+g.ref;im.alt=name(g);a.append(im)}a.append(E("h3",name(g)),E("p",g?.availability||"",g?.availability==="available"?"ok":"warn"));return a}
function preview(ids){const grid=E("div","","preview");ids.filter(Boolean).forEach(id=>grid.append(photo(garment(id))));return grid}
const localDate=()=>{const d=new Date();return new Date(d.getTime()-d.getTimezoneOffset()*60000).toISOString().slice(0,10)};
function catalog(){panel.append(E("h2","Wardrobe catalog"));const grid=E("div","","grid");
 garments().forEach(g=>{const a=photo(g);a.append(E("p","Last confirmed area: "+byArea(g.last_area_id),"muted"),E("p","Last seen: "+(g.last_seen?new Date(g.last_seen).toLocaleString():"Unknown"),"muted"));const s=areaSelect();a.append(s,button("Put away",()=>api("/api/garments/"+g.id+"/put-away",{area_id:s.value})));grid.append(a)});panel.append(grid);if(!garments().length)panel.append(E("p","Scan a garment or load the synthetic demo to start."));
 const title=input("text"),kind=select([["rail","Rail"],["shelf","Shelf"],["drawer","Drawer"],["other","Other"]],"shelf"),visible=input("checkbox");panel.append(E("h3","Add storage area"));const row=E("div","","row");row.append(label("Name",title),label("Type",kind),label("Camera visible",visible),button("Add",()=>api("/api/areas",{name:title.value,kind:kind.value,visible:visible.checked})));panel.append(row)}
function cameraPanel(){
 const section=E("article","","camera-panel");
 section.append(E("h2","Live wardrobe camera"),E("p","Connect to the XIAO CameraWebServer on your local Wi-Fi. Preview stays local; only Capture & process creates an inventory observation.","muted"));
 const address=input("text",cameraAddress);address.placeholder="192.168.x.x";address.autocomplete="off";address.setAttribute("aria-label","Camera IPv4 address");
 const visibleAreas=state.areas.filter(a=>a.visible),area=select(visibleAreas.map(a=>[a.id,a.name]),cameraArea);
 if(!area.value&&visibleAreas.length)area.value=visibleAreas[0].id;
 const controls=E("div","","row"),actions=E("div","","row"),status=E("p","Checking camera…","muted"),viewport=E("div","","camera-viewport");
 status.setAttribute("role","status");status.setAttribute("aria-live","polite");
 const placeholder=E("p","Connect your camera to start the live preview.","camera-placeholder"),image=E("img");
 image.alt="Live wardrobe camera feed";image.hidden=true;viewport.append(placeholder,image);
 let mounted=true,busy=false,previewing=false,requestId=null,info=null,previewStarted=0,polling=false;
 function localButton(text,fn,cls=""){const b=E("button",text,cls);b.type="button";b.onclick=async()=>{
   if(busy||!mounted)return;busy=true;syncButtons();msg("");
   try{await fn();if(mounted)await poll()}
   catch(err){if(mounted)msg(err.message)}
   finally{busy=false;if(mounted)syncButtons()}
 };return b}
 function stopImage(){previewing=false;image.removeAttribute("src");image.hidden=true;placeholder.hidden=false}
 function startImage(){if(!mounted)return;previewing=true;previewStarted=Date.now();placeholder.hidden=true;image.hidden=false;image.src="/api/live-camera/stream?t="+Date.now()}
 image.onerror=()=>{if(mounted&&previewing){stopImage();status.textContent="Preview failed. Check the camera IP, port 81 and other viewers.";status.className="warn";msg("Preview failed. Check the camera IP, port 81 and other viewers.")}};
 const connect=localButton("Connect & preview",async()=>{
   cameraAddress=address.value.trim();cameraArea=area.value;requestId=null;
   if(!cameraAddress||!cameraArea)throw Error("Enter the camera IPv4 address and select a visible area.");
   stopImage();info=await api("/api/live-camera/connect",{ip:cameraAddress,area_id:cameraArea});
   startImage();msg("Camera connected. Waiting for live frames.",true)
 },"primary");
 const start=localButton("Start preview",async()=>{startImage()});
 const stop=localButton("Stop preview",async()=>{stopImage();info=await api("/api/live-camera/stop",{})});
 const disconnect=localButton("Disconnect",async()=>{stopImage();info=await api("/api/live-camera/disconnect",{});requestId=null;cameraAddress="";address.value=""});
 const capture=localButton("Capture & process",async()=>{
   if(!requestId)requestId=newUuid();
   status.textContent=health.mode==="cloud"?"Sending one snapshot for cloud analysis…":"Storing one snapshot for review…";
   await api("/api/live-camera/snapshot",{capture_id:requestId});
   requestId=null;
   // Update inventory state without rerendering or interrupting the live image.
   state=await api("/api/state");msg("Snapshot processed. Check Review for unresolved sightings.",true)
 },"primary");
 const review=localButton("Open review",async()=>{tab="reviews";await refresh()});
 function syncButtons(){
   const isConnected=Boolean(info?.connected),streaming=Boolean(info?.streaming);
   connect.disabled=busy||previewing||streaming||!visibleAreas.length;
   start.disabled=busy||!isConnected||previewing||streaming;
   stop.disabled=busy||(!previewing&&!streaming);
   disconnect.disabled=busy||!isConnected;
   capture.disabled=busy||!isConnected||(streaming&&!info.frame_ready)||(previewing&&!info?.frame_ready);
   address.disabled=busy||previewing||streaming;area.disabled=address.disabled;
 }
 async function poll(){
   if(!mounted||polling)return;
   polling=true;
   try{const next=await api("/api/live-camera/status");if(!mounted)return;info=next;
     if(info.error&&previewing&&Date.now()-previewStarted>2000)stopImage();
     if(!busy){
       status.textContent=info.error||(!info.connected?"Disconnected":info.streaming?(info.frame_ready?"Live · "+byArea(info.area_id)+" · last frame "+new Date(info.last_frame_at).toLocaleTimeString():"Waiting for a fresh frame…"):"Camera connected · preview stopped · "+byArea(info.area_id));
       status.className=info.error?"warn":info.frame_ready?"ok":"muted";
     }
     syncButtons();
   }catch(err){if(mounted){status.textContent="Camera status unavailable: "+err.message;status.className="warn"}}
   finally{polling=false}
 }
 controls.append(label("Camera IPv4",address),label("Camera-visible area",area),connect);
 actions.append(start,stop,capture,disconnect,review);
 section.append(controls,status,viewport,actions,E("p",health.mode==="cloud"?"Cloud mode: each Capture & process click sends a single image for analysis. No continuous cloud processing.":"Offline mode: captures are kept for manual review; no cloud requests.","muted"));
 if(!visibleAreas.length)section.append(E("p","Add a camera-visible storage area in Wardrobe before connecting.","warn"));
 panel.append(section);syncButtons();poll();
 const timer=setInterval(poll,1500);
 cameraCleanup=()=>{mounted=false;clearInterval(timer);stopImage()};
}
function scan(){cameraPanel();panel.append(E("h2","Scan a storage area"),E("p",health.mode==="cloud"?"Selected photos will be sent to the cloud vision model.":"Offline mode stores images for manual review; it does not infer garments."));
 const area=areaSelect(),files=input("file");files.accept="image/jpeg,image/png,image/webp";files.multiple=true;const source=select([["phone","Phone scan"],["setup","Setup photos"]],"phone");const row=E("div","","row");
 let capture=null;files.onchange=()=>capture=null;area.onchange=source.onchange=()=>capture=null;
 row.append(label("Area",area),label("Source",source),label("1–4 ordered photos",files),button("Process photos",async()=>{if(!files.files.length)throw Error("Choose photos");if(!capture)capture={id:newUuid(),at:new Date().toISOString()};const f=new FormData();f.append("capture_id",capture.id);f.append("captured_at",capture.at);f.append("area_id",area.value);f.append("source",source.value);for(const file of files.files)f.append("files",file);await api("/api/captures",f);capture=null;tab="reviews"},"primary"));panel.append(row);
 if(health.mode==="offline"){panel.append(E("h3","Synthetic demonstration"),E("p","Scripted events for testing the workflow, not AI predictions.","muted"));const d=E("div","","row");for(const step of ["setup","rescan","remove","empty-hanger","return","ambiguous"])d.append(button(step,()=>api("/api/demo/"+step,{})));panel.append(d)}}
function reviews(){panel.append(E("h2","In-app confirmations"));if(!state.reviews.length)panel.append(E("p","No unresolved sightings."));
 for(const r of state.reviews){const p=r.proposal,a=E("article");if(r.ref){let im=E("img");im.src="/"+r.ref;im.style.maxWidth="180px";im.alt="Sighting";a.append(im)}
 a.append(E("h3",p.count===null?p.action:(p.count+" of "+p.candidates.length+" similar garments visible")),E("p",p.reason),E("p","Confidence: "+p.confidence.toFixed(2),"muted"));
 const candidates=[...new Set([p.garment_id,...p.candidates].filter(Boolean))];a.append(preview(candidates));
 const g=select(idSelect(garments()),p.garment_id||candidates[0]||"");const cat=select(["shirt","t-shirt","polo","trousers","jeans","shorts","jacket","sweater","other"].map(x=>[x,x]),p.category||"");const color=input("text",p.color||""),pattern=input("text",p.pattern||"");
 const row=E("div","","row");row.append(label("Existing item",g),button("Confirm in storage",()=>api("/api/reviews/"+r.id,{action:"present",garment_id:g.value})),button("Confirm removed",()=>api("/api/reviews/"+r.id,{action:"remove",garment_id:g.value})),label("Category",cat),label("Colour",color),label("Pattern",pattern),button("Add as new",()=>api("/api/reviews/"+r.id,{action:"add",category:cat.value,color:color.value,pattern:pattern.value})),button("Dismiss",()=>api("/api/reviews/"+r.id,{action:"dismiss"})));a.append(row);panel.append(a)}}
function outfit(){panel.append(E("h2","Outfit builder"));const t=select(idSelect(garments().filter(g=>tops.has(g.category))),selectedTop),b=select(idSelect(garments().filter(g=>bottoms.has(g.category))),bottom),l=select(idSelect(garments().filter(g=>g.category==="jacket")),layer,"No jacket"),n=input("text");const update=()=>{selectedTop=t.value;bottom=b.value;layer=l.value;view.replaceChildren(preview([selectedTop,bottom,layer]))};const view=E("div");[t,b,l].forEach(x=>x.onchange=update);update();const row=E("div","","row");row.append(label("Top",t),label("Bottom",b),label("Layer",l),label("Save name",n),button("Save favorite",()=>api("/api/favorites",{name:n.value,garment_ids:[selectedTop,bottom,layer].filter(Boolean)}),"primary"));panel.append(row,view);
 const occasion=input("text","casual");panel.append(E("h3","Recommend from available wardrobe"),label("Occasion",occasion),button("Generate",async()=>{const r=await api("/api/recommend",{occasion:occasion.value});if(!r.outfits.length)throw Error("No available top and bottom");tab="today"}))}
function today(){panel.append(E("h2","Today's outfit"),E("p","Only confirmed outfits enter history. You may correct a suggestion or add a folded item."));
 const s=select(state.suggestions.map(x=>[x.id,x.kind+" · "+new Date(x.selection_at).toLocaleString()]),currentSuggestion||"","Manual confirmation");const list=E("div","","row");let selectedReviews=[];
 function populate(){list.replaceChildren();const selected=state.suggestions.find(x=>x.id===s.value);const ids=new Set(selected?.ids||[]);for(const g of garments()){let c=input("checkbox");c.value=g.id;c.checked=ids.has(g.id);list.append(label(name(g),c))}selectedReviews=selected?.review_ids||[]}
 s.onchange=()=>{currentSuggestion=s.value;populate()};populate();
 const time=input("datetime-local",(()=>{const d=new Date();return new Date(d.getTime()-d.getTimezoneOffset()*60000).toISOString().slice(0,16)})());
 panel.append(label("Suggestion",s),list,label("When worn (manual / recommendation)",time),button("Confirm outfit",async()=>{const ids=[...list.querySelectorAll("input:checked")].map(x=>x.value);const reviews=state.reviews.filter(r=>selectedReviews.includes(r.id)&&[r.proposal.garment_id,...r.proposal.candidates].some(i=>ids.includes(i))).map(r=>r.id);await api("/api/wear",{garment_ids:ids,worn_at:new Date(time.value).toISOString(),suggestion_id:s.value||null,removal_review_ids:reviews});currentSuggestion=null;tab="history"},"primary"))}
function planner(){panel.append(E("h2","Saved outfits and date planner"));for(const f of state.favorites){const a=E("article");a.append(E("h3",f.name),preview(f.ids));const day=input("date",localDate());a.append(label("Date",day),button("Schedule",()=>api("/api/plans",{date:day.value,favorite_id:f.id})));panel.append(a)}
 panel.append(E("h3","Planned outfits"));for(const p of state.plans){let a=E("article");a.append(E("h3",p.date),preview(p.ids),E("p","Availability reflects current inventory, not the planned date.","muted"));const t=select(idSelect(garments().filter(g=>tops.has(g.category))),p.ids.find(i=>tops.has(garment(i)?.category))),b=select(idSelect(garments().filter(g=>bottoms.has(g.category))),p.ids.find(i=>bottoms.has(garment(i)?.category))),l=select(idSelect(garments().filter(g=>g.category==="jacket")),p.ids.find(i=>garment(i)?.category==="jacket")||"","No jacket");a.append(t,b,l,button("Update this date only",()=>api("/api/plans",{date:p.date,favorite_id:p.favorite_id,garment_ids:[t.value,b.value,l.value].filter(Boolean)})));panel.append(a)}}
function history(){panel.append(E("h2","Confirmed wear history"));for(const h of state.history){let a=E("article");a.append(E("h3",new Date(h.worn_at).toLocaleString()),preview(h.ids));panel.append(a)}if(!state.history.length)panel.append(E("p","No confirmed outfits yet."))}
function render(){if(cameraCleanup){cameraCleanup();cameraCleanup=null}panel.replaceChildren();document.querySelectorAll("#nav button").forEach(b=>b.classList.toggle("active",b.dataset.tab===tab));({catalog,scan,reviews,outfit,today,planner,history})[tab]();}
async function refresh(){[state,health]=await Promise.all([api("/api/state"),api("/health")]);$("#mode").textContent=health.mode==="cloud"?"Cloud · Astra":"Offline demo";render()}
document.querySelectorAll("#nav button").forEach(b=>b.onclick=()=>{if(!state){msg("The app is still loading. If this persists, refresh the page.");return}tab=b.dataset.tab;msg("");render()});
refresh().catch(e=>{msg("Unable to load the wardrobe: "+e.message);panel.replaceChildren(E("p","Check the Python server and reload this page."));$("#mode").textContent="Connection error"});
})();
