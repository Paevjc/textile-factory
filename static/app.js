(() => {
"use strict";
const $=s=>document.querySelector(s), panel=$("#panel"),nav=document.querySelectorAll("#nav button");
const E=(tag,text="",cls="")=>{const n=document.createElement(tag); n.textContent=text;n.className=cls;return n};
function newUuid(){const b=crypto.getRandomValues(new Uint8Array(16));b[6]=(b[6]&15)|64;b[8]=(b[8]&63)|128;const h=Array.from(b,x=>x.toString(16).padStart(2,"0")).join("");return [h.slice(0,8),h.slice(8,12),h.slice(12,16),h.slice(16,20),h.slice(20)].join("-")}
 let state,health,tab=globalThis.location?.hash==="#removal-test"?"scan":"outfit",currentSuggestion=null;
 const slots=[["Layers",new Set(["jacket"])],["Tops",new Set(["shirt","t-shirt","polo","sweater"])],["Bottoms",new Set(["trousers","jeans","shorts"])]];
 const look=[undefined,undefined,undefined];
 let cleanupUpload;
let cameraCleanup=null,cameraAddress="",showRail=false;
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
// Reserve the next free display name for the original rail, even in older catalogs.
function nextCameraName(cameras){
 const names=new Set(cameras.map(camera=>camera.name));
 let n=2;
 while(names.has("Camera "+n))n++;
 return "Camera "+n;
}
const byArea=id=>id==="rail"?nextCameraName(state.areas.filter(a=>a.visible)):state.areas.find(a=>a.id===id)?.name||"Wardrobe";
const idSelect=arr=>arr.map(g=>[g.id,name(g)]);
 function photo(g,real=false){const a=E("article");if(g?.ref){const im=E("img");im.src="/"+(real?g.ref:g.art||g.ref);im.alt=name(g);im.loading="lazy";a.append(im)}a.append(E("h3",name(g)),E("p",g?.availability||"",g?.availability==="available"?"ok":"warn"));if(g?.learned)a.append(E("small",`${g.learned} confirmed views`));return a}
function preview(ids){const grid=E("div","","preview");ids.filter(Boolean).forEach(id=>grid.append(photo(garment(id)||state.archived_garments?.find(g=>g.id===id))));return grid}
const localDate=()=>{const d=new Date();return new Date(d.getTime()-d.getTimezoneOffset()*60000).toISOString().slice(0,10)};
function catalog(){panel.append(E("h2","Wardrobe catalog"));const grid=E("div","","grid");
 garments().forEach(g=>{
  const a=photo(g);
  if(g.scene_hint)a.append(E("p","Last scan: "+g.scene_hint,"muted"));
  a.append(E("p","Last seen: "+(g.last_seen?new Date(g.last_seen).toLocaleString():"Unknown"),"muted"));
  if(g.availability!=="available")a.append(button("Put away",()=>api("/api/garments/"+g.id+"/put-away",{})));
  a.append(action("Delete",()=>{
   if(!confirm(`Delete ${name(g)} from your wardrobe? Past outfit records will be kept.`))return;
   run(()=>api("/api/garments/"+g.id,{},"DELETE"))()
  },"danger"));
  grid.append(a)
 });
 panel.append(grid);if(!garments().length)panel.append(E("p","Choose + Add clothes to start."))
}
// Manage push cameras independently so status updates never restart the manual preview.
function motionPanel(){
 const section=E("article","","camera-panel motion-panel"),heading=E("div","","row");
 const refreshButton=E("button","Refresh cameras"),notice=E("p","","muted"),status=E("p","","warn");
 const areas=E("fieldset","","motion-areas"),setup=E("div","","motion-setup");
 const token=E("code"),endpoint=E("code"),title=E("strong"),hide=E("button","Hide token");
 const port=location.port||"80";
 let mounted=true,busy=false,info,setupArea=null,tokenVersion=0;
 status.setAttribute("role","status");
 areas.setAttribute("aria-label","Camera uploads");
 heading.append(E("h2","Automatic cameras"),refreshButton);
 section.append(heading,E("p","Each ESP32-CAM checks its own view every 5 seconds. It sends 2–3 photos when a change lasts."),notice,status,areas);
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
   for(const area of info.areas){
     if(area.area_id==="rail"&&!showRail)continue;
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
   if(info.can_manage)areas.append(action("Add camera",()=>perform(addCamera)));
 }

 // Reuse the original endpoint before allocating new ones. Pairing is always explicit.
 async function addCamera(){
   if(!showRail&&info.areas.some(a=>a.area_id==="rail")){
     showRail=true;showAreas();return;
   }
   await api("/api/areas",{name:nextCameraName(info.areas),kind:"other",visible:true});
   if(mounted)await load();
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
     if(current.mode==="cloud"&&!window.confirm("Allow automatic cloud analysis for "+area.name+"? Event photos, wardrobe references and confirmed examples will be sent to Astra."))return;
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
   const rail=info.areas.find(a=>a.area_id==="rail");
   if(rail){
     // Keep Camera 2 visible when returning to a setup that already has Camera 3.
     if(rail.enabled||rail.event_count||info.areas.some(a=>/^Camera \d+$/.test(a.name)))showRail=true;
     rail.name=nextCameraName(info.areas);
   }
   info.areas.sort((a,b)=>(b.area_id==="auto")-(a.area_id==="auto")||a.name.localeCompare(b.name,undefined,{numeric:true}));
   notice.textContent=health.mode==="cloud"?"Cloud mode sends each enabled camera’s event photos, wardrobe references and confirmed examples to Astra automatically.":"Local mode suggests colour matches for review. Photos stay local.";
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
// Motion hints are ephemeral: no snapshot, inventory event or network request.
function motionTracker(image,output){
 const canvas=E("canvas");canvas.width=60;canvas.height=45;
 const ctx=canvas.getContext?.("2d",{willReadFrequently:true});
 let prior;
 return reset=>{
  if(reset){prior=null;output.textContent="";return}
  if(!ctx||!image.naturalWidth)return;
  ctx.drawImage(image,0,0,60,45);
  const frame=ctx.getImageData(0,0,60,45).data;
  if(prior){
   const cells=Array(9).fill(0);
   for(let i=0;i<frame.length;i+=4){
    const change=Math.abs(frame[i]-prior[i])+Math.abs(frame[i+1]-prior[i+1])+Math.abs(frame[i+2]-prior[i+2]);
    if(change>105)cells[Math.floor(i/3600)*3+Math.floor((i/4%60)/20)]++
   }
   const max=Math.max(...cells),index=cells.indexOf(max);
   output.textContent=cells.reduce((a,b)=>a+b)>1400?"View changed · adapting to the new scene":
    max<25?"View steady":"Change near "+["upper","middle","lower"][Math.floor(index/3)]+" "+["left","centre","right"][index%3]
  }
  prior=frame
 }
}
function cameraPanel(){
 const section=E("article","","camera-panel");
 section.append(E("h2","Live wardrobe camera"),E("p","Point the ESP32 camera at your wardrobe. CameraWebServer preview tracks changes locally. Use Capture & process to check the clothes in view.","muted"));
 const address=input("text",cameraAddress);address.placeholder="192.168.x.x";address.autocomplete="off";address.setAttribute("aria-label","Camera IPv4 address");
 const controls=E("div","","row"),actions=E("div","","row"),status=E("p","Checking camera…","muted"),viewport=E("div","","camera-viewport");
 status.setAttribute("role","status");status.setAttribute("aria-live","polite");
 const placeholder=E("p","Connect your camera to start the live preview.","camera-placeholder"),image=E("img");
 image.alt="Live wardrobe camera feed";image.hidden=true;viewport.append(placeholder,image);
 const motion=E("p","","muted"),track=motionTracker(image,motion);
 let mounted=true,busy=false,previewing=false,requestId=null,info=null,previewStarted=0,polling=false;
 function localButton(text,fn,cls=""){const b=E("button",text,cls);b.type="button";b.onclick=async()=>{
   if(busy||!mounted)return;busy=true;syncButtons();msg("");
   try{await fn();if(mounted)await poll()}
   catch(err){if(mounted)msg(err.message)}
   finally{busy=false;if(mounted)syncButtons()}
 };return b}
 function stopImage(){previewing=false;track(true);image.removeAttribute("src");image.hidden=true;placeholder.hidden=false}
 function startImage(){if(!mounted)return;previewing=true;previewStarted=Date.now();placeholder.hidden=true;image.hidden=false;image.src="/api/live-camera/stream?t="+Date.now()}
 image.onerror=()=>{if(mounted&&previewing){stopImage();status.textContent="Preview failed. Check the camera IP, port 81 and other viewers.";status.className="warn";msg("Preview failed. Check the camera IP, port 81 and other viewers.")}};
 const connect=localButton("Connect & preview",async()=>{
   cameraAddress=address.value.trim();requestId=null;
   if(!cameraAddress)throw Error("Enter the camera IPv4 address.");
   stopImage();info=await api("/api/live-camera/connect",{ip:cameraAddress});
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
   connect.disabled=busy||previewing||streaming;
   start.disabled=busy||!isConnected||previewing||streaming;
   stop.disabled=busy||(!previewing&&!streaming);
   disconnect.disabled=busy||!isConnected;
   capture.disabled=busy||!isConnected||(streaming&&!info.frame_ready)||(previewing&&!info?.frame_ready);
   address.disabled=busy||previewing||streaming;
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
   if(previewing&&info.frame_ready)track(false);
   }catch(err){if(mounted){status.textContent="Camera status unavailable: "+err.message;status.className="warn"}}
   finally{polling=false}
 }
 const jump=E("a","Go to removal test");jump.href="#removal-test";
 controls.append(label("Camera IPv4",address),connect,jump);
 actions.append(start,stop,capture,disconnect,review);
 section.append(controls,status,viewport,motion,actions,E("p",health.mode==="cloud"?"Cloud vision checks hanging and folded items per snapshot using prior scans, references and confirmed examples.":"Local mode gives motion and colour hints. Photos stay local.","muted"));
 const test=removalTest();
 section.append(test.node);
 panel.append(section);syncButtons();poll();
 const timer=setInterval(poll,1500);
 return ()=>{mounted=false;clearInterval(timer);stopImage();test.close()};
}
function removalTest(){
 const node=E("section","","removal-test"), frames=E("div","","preview"),controls=E("div","","row");
 node.id="removal-test";
 const notice=E("p"), results=E("div"), tally=E("p","","muted");
 notice.setAttribute("role","status");
 const kind=select([["hanging","Hanging shirt"],["folded","Folded shirt"],["similar","Similar shirts"],["empty","Empty hanger / no garment removed"],["occluded","Occlusion / no garment removed"]],"hanging");
 const labels=["Before","During","After"], shots=[null,null,null];
 let busy=false,closed=false,attempt=null,total=0,top1=0,top3=0,controlsCount=0,falseAlerts=0;
 const buttons=labels.map((title,i)=>action("Capture "+title,()=>take(i)));
 const predict=action("Predict removed garment",async()=>{
  busy=true;sync();notice.textContent="Comparing frames…";
  try{
   const data=new FormData();
   for(const shot of shots.filter(Boolean))data.append("files",shot.blob,"frame.jpg");
   const response=await api("/api/removal-test",data);
   if(closed)return;
   attempt=response;notice.textContent=response.reason;
    const ids=response.candidates;
    const names=new Map(),counts=new Map();
    for(const g of garments()){
     const color=(g.color||"").trim();
     const base=[color&&!/^#[0-9a-f]+$/i.test(color)&&color!=="unknown"?color:"",g.category].filter(Boolean).join(" ");
     const title=base.charAt(0).toUpperCase()+base.slice(1);
     const key=title.toLowerCase(), n=(counts.get(key)||0)+1;
     counts.set(key,n);names.set(g.id,n===1?title:`${title} (${n})`)
    }
    function reference(g){
     const image=E("img");image.src="/"+g.ref;image.alt="Front photo of "+names.get(g.id);return image
    }
    const list=E("ol");
    for(const id of ids){
     const g=garment(id);
     if(!g)continue;
     const item=E("li");
     if(g.ref){
      const preview=E("span","","test-reference");
      const toggle=action(names.get(id),()=>{
       preview.hidden=false;
       toggle.setAttribute("aria-expanded",String(toggle.getAttribute("aria-expanded")!=="true"))
      },"candidate-label");
      toggle.setAttribute("aria-expanded","false");
      toggle.onkeydown=e=>{if(e.key==="Escape"){toggle.setAttribute("aria-expanded","false");preview.hidden=true}};
      toggle.onfocus=()=>{preview.hidden=false};
      toggle.onpointerenter=()=>{preview.hidden=false};
      preview.append(reference(g));item.append(toggle,preview)
     }else item.textContent=names.get(id);
     list.append(item)
    }
    const truth=select([["none","No garment removed"],...names],"","Reveal actual result…");
    const chosen=E("div","","test-outcome-reference");
    truth.onchange=()=>{
     const g=garment(truth.value);
     chosen.replaceChildren(...(g?.ref?[reference(g)]:[]))
    };
   const score=action("Score trial",()=>{
    if(!truth.value){notice.textContent="Select what actually happened first.";return}
    truth.disabled=score.disabled=true;
    if(truth.value==="none"){
     controlsCount++;if(ids.length)falseAlerts++;
     notice.textContent=ids.length?"False alert: nothing was removed.":"Correct: no removal reported."
    }else{
     total++;if(ids[0]===truth.value)top1++;if(ids.includes(truth.value))top3++;
     notice.textContent=ids[0]===truth.value?"Correct first guess.":ids.includes(truth.value)?"Actual garment was in the shortlist.":"Actual garment was not identified."
    }
    tally.textContent=`This session · First guess ${top1}/${total} · Shortlist ${top3}/${total} · False alerts ${falseAlerts}/${controlsCount}`
   });
    results.replaceChildren(E("h3",ids.length?"Ranked candidates":"No supported removal"),list,label("Actual outcome",truth),chosen,score);
  }catch(e){if(!closed)notice.textContent=e.message}
  finally{busy=false;sync()}
 },"primary");
 function sync(){
  buttons.forEach((b,i)=>b.disabled=busy||Boolean(attempt)||(i>0&&!shots[0])||(i===1&&Boolean(shots[2])));
  predict.disabled=busy||Boolean(attempt)||!shots[0]||!shots[2];reset.disabled=busy;kind.disabled=busy||Boolean(shots[0]);
 }
 function clear(){
  for(let i=0;i<shots.length;i++){if(shots[i])URL.revokeObjectURL(shots[i].url);shots[i]=null}
 }
 function show(){
  frames.replaceChildren();
  shots.forEach((shot,i)=>{
   const card=E("article");card.append(E("h3",labels[i]));
   if(shot){const im=E("img");im.src=shot.url;im.alt=labels[i]+" test frame";card.append(im)}
   else card.append(E("p",i===1?"Optional: hold the garment in view as it leaves.":"Waiting for frame","muted"));
   frames.append(card)
  })
 }
 async function take(i){
  busy=true;sync();
  try{
   const r=await fetch("/api/live-camera/test-frame",{cache:"no-store"});
   if(!r.ok)throw Error((await r.json()).detail);
   const blob=await r.blob();
   if(closed)return;
   if(i===0)clear();
   if(shots[i])URL.revokeObjectURL(shots[i].url);
   shots[i]={blob,url:URL.createObjectURL(blob)};
   notice.textContent=labels[i]+" frame captured.";show()
  }catch(e){if(!closed)notice.textContent=e.message}
  finally{busy=false;sync()}
 }
 const reset=action("New trial",()=>{clear();attempt=null;results.replaceChildren();notice.textContent="";show();sync()});
 controls.append(...buttons,predict,reset);
 node.append(E("h2","Removal test"),E("p","Connect and start preview. Keep the camera steady. Capture before, optionally during, and after one action. Reveal the answer only after the prediction."),
  label("Test scenario",kind),controls,frames,notice,results,tally,
  E("p",health.mode==="cloud"?"Predict sends only these chosen frames and front references to cloud vision.":"Local mode ranks colour matches; it may not distinguish similar shirts.","muted"),
  E("p","Test frames and scores reset when you leave Scan. The test does not update inventory or training examples.","muted"));
 show();sync();
 return {node,close(){closed=true;clear()}};
}
function scan(){
 const stopMotion=motionPanel(),stopLive=cameraPanel();
 cameraCleanup=()=>{stopMotion();stopLive()};
 panel.append(E("h2","Scan a storage area"),E("p",health.mode==="cloud"?"Selected photos and confirmed examples will be sent to the cloud vision model.":"Local colour matching suggests possibilities for review. Keep the camera still and compare before and after views."));
 const files=input("file");files.accept="image/jpeg,image/png,image/webp";files.multiple=true;const row=E("div","","row");
 let capture=null;files.onchange=()=>capture=null;
 row.append(label("1–4 ordered photos",files),button("Process photos",async()=>{if(!files.files.length)throw Error("Choose photos");if(!capture)capture={id:newUuid(),at:new Date().toISOString()};const f=new FormData();f.append("capture_id",capture.id);f.append("captured_at",capture.at);f.append("source","phone");for(const file of files.files)f.append("files",file);await api("/api/captures",f);capture=null;tab="reviews"},"primary"));panel.append(row);
 if(health.mode==="offline"){
  panel.append(E("h3","Synthetic demonstration"),E("p","Scripted events for testing the workflow, not AI predictions.","muted"));
  const d=E("div","","row");
  for(const step of ["setup","rescan","remove","empty-hanger","return","ambiguous"])d.append(button(step,()=>api("/api/demo/"+step,{})));
  const testShirts=button("Load test shirts",async()=>{await api("/api/demo/test-shirts",{});tab="catalog"});
  testShirts.disabled=garments().length>0;
  panel.append(d,testShirts,E("p","Load five fictional test shirts in an empty demo wardrobe.","muted"))
 }
}
// Passive updates touch only the two labels. Keep forms and live video mounted.
function showCounts({reviews,selections}){
 for(const button of nav){
   const key=button.dataset.tab;
   if(key!=="reviews"&&key!=="today")continue;
   const count=key==="reviews"?reviews:selections;
   const title=key==="reviews"?"Review":"Today";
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

// Label the exact image the server can learn. A crop can differ from every scene frame.
function reviewEvidence(card,r){
 const frames=r.motion_frames;
 const area=byArea(r.area_id),strip=E("div","",frames?.length?"motion-frames":"review-stills");
 let reference;
 function addFrame(path,caption,isReference=false){
   if(!/^images\/[\w-]+\.jpg$/.test(path))return;
   const figure=E("figure"),image=E("img"),title=E("figcaption",caption);
   image.src="/"+path;image.alt=area+" · "+caption;image.loading="lazy";
   if(isReference){
     reference=caption;
     title.append(E("span","Reference","reference-label"));
   }
   figure.append(title,image);strip.append(figure);
 }
 if(frames?.length){
   const labels=frames.length===3?["Before","Movement","After"]:["Before","After"];
   const index=frames[r.proposal.frame]===r.ref?r.proposal.frame:frames.indexOf(r.ref);
   frames.forEach((path,i)=>addFrame(path,labels[i],i===index));
   if(r.ref&&index===-1)addFrame(r.ref,"Detail",true);
   card.append(E("p",area+" · "+new Date(r.captured_at).toLocaleString(),"muted"));
 }else{
   if(r.ref)addFrame(r.ref,"Sighting",true);
   if(r.latest&&r.latest!==r.ref)addFrame(r.latest,"Latest frame");
 }
 card.append(strip);
 return reference;
}
function reviews(){panel.append(E("h2","In-app confirmations"));if(!state.reviews.length)panel.append(E("p","No unresolved sightings."));
 for(const r of state.reviews){const p=r.proposal,a=E("article"),reference=reviewEvidence(a,r);
  a.append(E("h3",p.count===null?"Check this sighting":(p.count+" of "+p.candidates.length+" similar garments visible")),E("p",p.reason));
  const candidates=[...new Set([p.garment_id,...p.candidates].filter(Boolean))];
 const g=select(idSelect(garments()),p.garment_id||candidates[0]||"");const cat=select(["shirt","t-shirt","polo","trousers","jeans","shorts","jacket","sweater","other"].map(x=>[x,x]),p.category||"");const color=input("text",p.color||""),pattern=input("text",p.pattern||"");
  const choices=E("div","","preview"), learn=input("checkbox");
  for(const id of candidates){
   const card=photo(garment(id),true);
   card.append(action("Select",()=>{g.value=id;g.onchange()}));choices.append(card)
  }
  g.onchange=()=>{learn.checked=false;learn.disabled=!g.value;[...choices.children].forEach((el,j)=>el.classList.toggle("chosen",candidates[j]===g.value))};
  g.onchange();a.append(choices);
  const confirm=action=>api("/api/reviews/"+r.id,{action,garment_id:g.value,learn:learn.checked});
  const row=E("div","","row");row.append(label("Existing item",g));
  if(reference&&p.action!=="count"&&p.evidence!=="absence")row.append(label("Learn this view (only if “"+reference+"” clearly shows this item alone)",learn));
  row.append(button("Confirm in storage",()=>confirm("present")),button("Confirm removed",()=>confirm("remove")),button("Dismiss",()=>api("/api/reviews/"+r.id,{action:"dismiss"})));
  const more=E("details"),fields=E("div","","row");
  fields.append(label("Category",cat),label("Colour",color),label("Pattern",pattern),button("Add as new",()=>api("/api/reviews/"+r.id,{action:"add",category:cat.value,color:color.value,pattern:pattern.value})));
  more.append(E("summary","Register a new item from this sighting"),fields);a.append(row,more);panel.append(a)}}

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
  const choices=slots.map(([,types],i)=>{
   const ids=garments().filter(g=>types.has(g.category)&&g.availability==="available").map(g=>g.id);
   if(i===0)ids.push("");
   if(!ids.includes(look[i]))look[i]=ids[0];
   return ids
  });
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
  update();n.placeholder="Name this look";n.setAttribute("aria-label","Favorite name");
  const shuffle=action("↻ Shuffle",()=>{choices.forEach((ids,i)=>{if(ids.length>1)look[i]=ids[(ids.indexOf(look[i])+1+Math.floor(Math.random()*(ids.length-1)))%ids.length]});update()});
  shuffle.disabled=!choices.some(ids=>ids.length>1);
  controls.append(shuffle,n,save);
  const recommend=E("details");recommend.append(E("summary","Recommend from available wardrobe"),label("Occasion",occasion),button("Generate",async()=>{const r=await api("/api/recommend",{occasion:occasion.value});if(!r.outfits.length)throw Error("No available top and bottom");tab="today"}));
  panel.append(rack,controls,recommend)
 }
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
 if(cleanupUpload){cleanupUpload();cleanupUpload=null}
 if(cameraCleanup){cameraCleanup();cameraCleanup=null}
 panel.replaceChildren();
 nav.forEach(b=>b.classList.toggle("active",b.dataset.tab===tab));
 if(tab==="add")return;
 const draw=view||({catalog,scan,reviews,outfit,today,planner,history})[tab];draw();
}
async function loadState(){
 const [next,mode]=await Promise.all([api("/api/state"),api("/health")]);
 health=mode;setState(next);
 $("#mode").textContent=health.mode==="cloud"?"Cloud · Astra":"Local mode";
}
async function refresh(){await loadState();render()}
$("#add").onclick=()=>{if(state&&tab!=="add"){msg("");enroll()}};
nav.forEach(b=>b.onclick=()=>{
 if(!state){msg("The app is still loading. If this persists, refresh the page.");return}
 if(tab==="scan"&&b.dataset.tab==="scan")return;
 msg("");return openTab(b.dataset.tab);
});
setInterval(checkCounts,15000);
 refresh().then(()=>{if(globalThis.location?.hash==="#removal-test")$("#removal-test")?.scrollIntoView()})
  .catch(e=>{msg("Unable to load the wardrobe: "+e.message);panel.replaceChildren(E("p","Check the Python server and reload this page."));$("#mode").textContent="Connection error"});
})();
