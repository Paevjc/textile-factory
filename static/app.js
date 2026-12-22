(() => {
"use strict";
const $=s=>document.querySelector(s), panel=$("#panel"),nav=document.querySelectorAll("#nav button");
const E=(tag,text="",cls="")=>{const n=document.createElement(tag); n.textContent=text;n.className=cls;return n};
function newUuid(){const b=crypto.getRandomValues(new Uint8Array(16));b[6]=(b[6]&15)|64;b[8]=(b[8]&63)|128;const h=Array.from(b,x=>x.toString(16).padStart(2,"0")).join("");return [h.slice(0,8),h.slice(8,12),h.slice(12,16),h.slice(16,20),h.slice(20)].join("-")}
let state,health,tab="catalog",selectedTop="",bottom="",layer="",currentSuggestion=null;
let cameraCleanup=null,cameraAddress="",cameraArea="rail";
const tops=new Set(["shirt","t-shirt","polo","sweater"]),bottoms=new Set(["trousers","jeans","shorts"]);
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
// Manage push cameras independently so status updates never restart the manual preview.
function motionPanel(){
 const section=E("article","","camera-panel motion-panel"),heading=E("div","","row");
 const refreshButton=E("button","Refresh cameras"),notice=E("p","","muted"),status=E("p","","warn");
 const areas=E("fieldset","","motion-areas"),setup=E("div","","motion-setup");
 const token=E("code"),endpoint=E("code"),title=E("strong"),hide=E("button","Hide token");
 const port=location.port||"80";
 let mounted=true,busy=false,info,setupArea=null,tokenVersion=0;
 status.setAttribute("role","status");
 areas.setAttribute("aria-label","Camera uploads by area");
 heading.append(E("h2","Automatic cameras"),refreshButton);
 section.append(heading,E("p","Each ESP32-CAM checks one area every 5 seconds. It sends 2–3 photos when a change lasts."),notice,status,areas);
 panel.append(section);

 // The token lives only in this text node. Clear it even if the browser caches the page.
 function hideToken(){
   tokenVersion++;token.textContent="";endpoint.textContent="";setupArea=null;setup.hidden=true;
 }
 hideToken();hide.type="button";hide.onclick=hideToken;
 window.addEventListener("pagehide",hideToken);
 setup.append(title,E("p","In the camera’s serial monitor at 115200 baud, send four lines in order. Enter the Wi-Fi name, Wi-Fi password, upload URL and token. Replace <LAN-IP> with this computer’s private IPv4 address."),
   E("strong","Upload URL"),endpoint,E("strong","Camera token"),token,
   E("p","Copy the token before hiding it or leaving Scan. Disable and re-enable uploads to replace it. Restarting the server clears all pairings."),hide);

 function showAreas(){
   if(!info.can_manage||!info.areas.some(a=>a.area_id===setupArea&&a.enabled))hideToken();
   areas.replaceChildren();
   if(!info.can_manage)areas.append(E("p","Manage cameras on the server computer at http://127.0.0.1:"+port+".","muted"));
   if(info.lan_required)areas.append(E("p","Local connections only. For hardware tests on a trusted network, start the server with TEXTILE_CAMERA_LAN=1 before pairing. A restart clears all pairings.","warn"));
   if(!info.areas.length)areas.append(E("p","In Wardrobe, add a storage area and select Camera visible."));
   for(const area of info.areas){
     const row=E("div","","motion-area"),details=E("div"),name=E("div","","motion-name");
     name.append(E("strong",area.name),E("span",area.enabled?"Enabled":"Disabled",area.enabled?"ok":"muted"));
     const count=area.event_count+(area.event_count===1?" event":" events");
     const last=area.last_event_at?count+" · Latest event "+area.last_status+" · "+area.last_frame_count+" photos · "+new Date(area.last_event_at).toLocaleString():"No events yet";
     details.append(name,E("p",last,area.last_status==="failed"?"warn":"muted"));row.append(details);
     if(info.can_manage){
       const action=E("button",area.enabled?"Disable uploads":"Enable uploads",area.enabled?"":"primary");
       action.type="button";action.setAttribute("aria-label",action.textContent+" for "+area.name);
       action.onclick=()=>perform(()=>toggle(area));row.append(action);
     }
     areas.append(row);
     if(area.area_id===setupArea)areas.append(setup);
   }
 }

 // Only explicit enablement lets this camera submit events for processing.
 async function toggle(area){
   const enable=!area.enabled,version=tokenVersion;
   if(enable){
     if(setupArea!==null)throw Error("Copy and hide the current token before setting up another camera.");
     // Restarting for LAN access may have also switched the server to cloud mode.
     const current=await api("/health");
     if(!mounted||version!==tokenVersion)return;
     if(current.mode!==health.mode)throw Error("The server mode changed. Reload the page before pairing.");
     if(current.mode==="cloud"&&!window.confirm("Allow automatic cloud analysis for "+area.name+"? Event photos and wardrobe references will be sent to Astra."))return;
   }
   const url="/api/motion/"+encodeURIComponent(area.area_id)+(enable?"/enable":"/disable");
   const result=await api(url,undefined,"POST");
   if(!mounted)return;
   area.enabled=enable;
   if(enable&&version===tokenVersion){
     setupArea=area.area_id;title.textContent="Set up "+area.name;
     endpoint.textContent="http://<LAN-IP>:"+port+result.path;
     token.textContent=result.token;setup.hidden=false;
   }
   showAreas();
 }

 // Serialize requests so a late refresh cannot undo a newer enable or disable.
 async function perform(task){
   if(!mounted||busy)return;
   busy=true;areas.disabled=refreshButton.disabled=true;status.textContent="";
   try{await task()}
   catch(err){if(mounted)status.textContent=err.message}
   finally{busy=false;areas.disabled=refreshButton.disabled=false}
 }
 async function load(){
   const next=await api("/api/motion");if(!mounted)return;
   info=next;
   notice.textContent=health.mode==="cloud"?"Cloud mode sends each enabled camera’s event photos and wardrobe references to Astra automatically.":"Offline mode queues camera events for manual review. Photos stay local.";
   showAreas();
 }
 refreshButton.type="button";
 refreshButton.onclick=()=>perform(async()=>{
   // Include newly arrived inventory and review items on the next tab switch.
   await loadState();await load();
 });
 perform(load);
 return ()=>{mounted=false;hideToken();window.removeEventListener("pagehide",hideToken)};
}
function cameraPanel(){
 const section=E("article","","camera-panel");
 section.append(E("h2","Live wardrobe camera"),E("p","Manual preview uses CameraWebServer on local Wi-Fi. Preview stays local. Choose Capture & process to submit one snapshot.","muted"));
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
   const next=await api("/api/state");if(!mounted)return;
   setState(next);msg("Snapshot processed. Check Review for unresolved sightings.",true)
 },"primary");
 const review=localButton("Open review",()=>openTab("reviews"));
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
 return ()=>{mounted=false;clearInterval(timer);stopImage()};
}
function scan(){
 const stopMotion=motionPanel(),stopLive=cameraPanel();
 cameraCleanup=()=>{stopMotion();stopLive()};
 panel.append(E("h2","Scan a storage area"),E("p",health.mode==="cloud"?"Selected photos will be sent to the cloud vision model.":"Offline mode stores images for manual review; it does not infer garments."));
 const area=areaSelect(),files=input("file");files.accept="image/jpeg,image/png,image/webp";files.multiple=true;const source=select([["phone","Phone scan"],["setup","Setup photos"]],"phone");const row=E("div","","row");
 let capture=null;files.onchange=()=>capture=null;area.onchange=source.onchange=()=>capture=null;
 row.append(label("Area",area),label("Source",source),label("1–4 ordered photos",files),button("Process photos",async()=>{if(!files.files.length)throw Error("Choose photos");if(!capture)capture={id:newUuid(),at:new Date().toISOString()};const f=new FormData();f.append("capture_id",capture.id);f.append("captured_at",capture.at);f.append("area_id",area.value);f.append("source",source.value);for(const file of files.files)f.append("files",file);await api("/api/captures",f);capture=null;tab="reviews"},"primary"));panel.append(row);
 if(health.mode==="offline"){panel.append(E("h3","Synthetic demonstration"),E("p","Scripted events for testing the workflow, not AI predictions.","muted"));const d=E("div","","row");for(const step of ["setup","rescan","remove","empty-hanger","return","ambiguous"])d.append(button(step,()=>api("/api/demo/"+step,{})));panel.append(d)}}
// Passive updates touch only the two labels. Keep forms and live video mounted.
function showCounts({reviews,selections}){
 for(const button of nav){
   const key=button.dataset.tab;
   if(key!=="reviews"&&key!=="today")continue;
   const count=key==="reviews"?reviews:selections;
   const title=key==="reviews"?"Review":"Today's outfit";
   const text=count>0?title+" ("+count+")":title;
   if(button.textContent!==text)button.textContent=text;
 }
}
function setState(next){
 state=next;
 showCounts({reviews:state.reviews.length,selections:state.suggestions.filter(s=>s.kind==="selection").length});
}
let checkingCounts=false;
async function checkCounts(){
 if(!state||document.hidden||checkingCounts)return;
 checkingCounts=true;
 const previous=state;
 try{
   const counts=await api("/api/motion/notifications");
   if(state===previous)showCounts(counts);
 }catch{
   // Preserve the last counts during a network interruption. The next poll retries.
 }finally{checkingCounts=false}
}

// Fetch current inventory on entry. A slow response cannot replace a newer view.
async function openTab(target){
 tab=target;
 if(tab==="scan"){render();return}
 const pending=E("p","Loading wardrobe…","muted");
 render(()=>panel.append(pending));
 try{
   const next=await api("/api/state");
   if(panel.children[0]!==pending)return;
   setState(next);render();
 }catch(err){pending.textContent="Unable to load the wardrobe. "+err.message;pending.className="warn"}
}

// Keep camera evidence in capture order. A distinct crop helps identify a garment.
function reviewEvidence(card,r){
 const frames=r.motion_frames;
 if(!frames?.length){
   if(r.ref){const image=E("img");image.src="/"+r.ref;image.style.maxWidth="180px";image.alt="Sighting";card.append(image)}
   return;
 }
 const area=byArea(r.area_id),strip=E("div","","motion-frames");
 const labels=frames.length===3?["Before","Movement","After"]:["Before","After"];
 function addFrame(path,caption){
   if(!/^images\/[\w-]+\.jpg$/.test(path))return;
   const figure=E("figure"),image=E("img");
   image.src="/"+path;image.alt=area+" · "+caption;image.loading="lazy";
   figure.append(E("figcaption",caption),image);strip.append(figure);
 }
 frames.forEach((path,i)=>addFrame(path,labels[i]));
 if(r.ref&&!frames.includes(r.ref))addFrame(r.ref,"Detail");
 card.append(E("p",area+" · "+new Date(r.captured_at).toLocaleString(),"muted"),strip);
}
function reviews(){panel.append(E("h2","In-app confirmations"));if(!state.reviews.length)panel.append(E("p","No unresolved sightings."));
 for(const r of state.reviews){const p=r.proposal,a=E("article");reviewEvidence(a,r);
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
function render(view){
 if(cameraCleanup){cameraCleanup();cameraCleanup=null}
 panel.replaceChildren();
 nav.forEach(b=>b.classList.toggle("active",b.dataset.tab===tab));
 const draw=view||({catalog,scan,reviews,outfit,today,planner,history})[tab];draw();
}
async function loadState(){
 const [next,mode]=await Promise.all([api("/api/state"),api("/health")]);
 health=mode;setState(next);
 $("#mode").textContent=health.mode==="cloud"?"Cloud · Astra":"Offline demo";
}
async function refresh(){await loadState();render()}
nav.forEach(b=>b.onclick=()=>{
 if(!state){msg("The app is still loading. If this persists, refresh the page.");return}
 if(tab==="scan"&&b.dataset.tab==="scan")return;
 msg("");return openTab(b.dataset.tab);
});
setInterval(checkCounts,15000);
refresh().catch(e=>{msg("Unable to load the wardrobe: "+e.message);panel.replaceChildren(E("p","Check the Python server and reload this page."));$("#mode").textContent="Connection error"});
})();
