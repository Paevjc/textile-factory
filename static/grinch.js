// Grinch mode shares Scan's camera. The server owns enrollment, matching and arming.
(() => {
"use strict";
const E=(tag,text="",cls="")=>{const el=document.createElement(tag);el.textContent=text;el.className=cls;return el};
// The optional panel supplies its own style, independent of the active theme.
const style=E("link");style.rel="stylesheet";style.href="/static/grinch.css";document.head.append(style);
const button=(text,fn,cls="")=>{const b=E("button",text,cls);b.type="button";b.onclick=fn;return b};
function toggle(text){
 const label=E("label"),input=E("input");input.type="checkbox";
 label.append(input,E("span",text));return {label,input}
}
async function api(path,data){
 const opts=data?{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(data)}:{cache:"no-store"};
 const r=await fetch("/api/grinch/"+path,opts),body=await r.json();
 if(!r.ok)throw Error(typeof body.detail==="string"?body.detail:"Grinch mode is unavailable.");
 return body
}

// Page-scoped preferences. A user gesture enables audio or requests desktop access.
let sound=null,desktop=false;
function chime(){
 if(!sound)return;
 const tone=sound.createOscillator(),gain=sound.createGain(),t=sound.currentTime;
 tone.connect(gain);gain.connect(sound.destination);
 tone.frequency.setValueAtTime(740,t);tone.frequency.setValueAtTime(554,t+.18);
 gain.gain.setValueAtTime(.12,t);gain.gain.exponentialRampToValueAtTime(.001,t+.65);
 tone.start(t);tone.stop(t+.66)
}
function notify(id){
 try{chime()}catch{} // The in-app warning still works if audio is suspended.
 if(desktop&&window.Notification?.permission==="granted"){
   try{new window.Notification("Grinch mode",{body:"Check a wardrobe removal in Scan.",tag:"grinch-"+id})}
   catch{desktop=false}
 }
}

// Keep a stop control available across tabs, even if Scan is no longer mounted.
let current=null,state=null,request=0;
const banner=E("aside","","grinch-banner"),mode=E("strong"),alert=E("span"),failure=E("span","","warn");
alert.setAttribute("role","alert");failure.setAttribute("role","status");
const stop=button("Stop Grinch mode",async()=>{
 stop.disabled=true;
 try{await api("stop",{});await poll();await current?.refresh()}
 catch(e){failure.textContent=e.message}
 finally{stop.disabled=false}
});
banner.append(mode,alert,stop,failure);banner.hidden=stop.hidden=true;
document.querySelector("#nav").after(banner);
function report(next){
 const warnings=next.events.filter(e=>e.verdict==="mismatch"&&!e.feedback);
 // Keep outstanding warnings visible after reopening the page, without replaying sounds.
 if(state)for(const e of warnings)if(!state.events.some(old=>old.id===e.id))notify(e.id);
 state=next;
 mode.textContent=state.armed?(state.background?"Grinch mode · Background monitoring":"Grinch mode · Armed"):"Grinch mode";
 const latest=warnings[0],message=latest?
   "Unrecognised hand · "+latest.garment+" · "+new Date(latest.at).toLocaleString()+". Review in Scan.":"";
 if(alert.textContent!==message)alert.textContent=message;
 if(failure.textContent!==(state.error||""))failure.textContent=state.error||"";
 stop.hidden=!state.armed;
 banner.hidden=!(state.armed||latest||state.error);
 current?.draw()
}
async function poll(){
 const version=++request;
 try{
   const next=await api("status");
   if(version===request)report(next)
 }catch{
   if(version!==request)return;
   const message="Cannot check Grinch mode. Check your connection to the server.";
   if(failure.textContent!==message)failure.textContent=message;
   if(current||state?.armed)banner.hidden=false
 }
}

// Render diagnostics from the same short-lived JPEG as the landmarks. No live upload.
async function diagnostic(sample){
 if(!sample.preview.startsWith("data:image/jpeg;base64,"))throw Error("Invalid hand preview.");
 const image=new Image();image.src=sample.preview;await image.decode();
 const canvas=E("canvas");canvas.width=image.naturalWidth;canvas.height=image.naturalHeight;
 canvas.setAttribute("role","img");canvas.setAttribute("aria-label",sample.reason);
 const ctx=canvas.getContext("2d"),points=sample.points.map(([x,y])=>[x*canvas.width,y*canvas.height]);
 ctx.drawImage(image,0,0);
 if(points.length===21){
   const xs=points.map(p=>p[0]),ys=points.map(p=>p[1]),x=Math.min(...xs),y=Math.min(...ys);
   ctx.strokeStyle="#b3ff7b";ctx.fillStyle="#fff";ctx.lineWidth=Math.max(2,canvas.width/320);
   ctx.strokeRect(x-5,y-5,Math.max(...xs)-x+10,Math.max(...ys)-y+10);
   for(const [px,py] of points){
     ctx.beginPath();ctx.arc(px,py,ctx.lineWidth*1.5,0,Math.PI*2);ctx.fill();ctx.stroke()
   }
 }
 return canvas
}

function mount({section,cloud,getModel,stopPreview,refresh}){
 const root=E("details","","grinch"),summary=E("summary","Grinch mode"),badge=E("span","","grinch-badge");
 const guide=E("p","Checking profile…","muted"),counts=E("div","","grinch-counts"),settings=E("div","","grinch-controls");
 const controls=E("div","","grinch-controls"),capture=E("div","","grinch-capture"),notice=E("p","","warn");
 const activity=E("div"),background=toggle("Keep monitoring after leaving Scan or closing this page");
 const phone=toggle("Send generic alerts via ntfy.sh"),audio=toggle("Chime"),desktopAlerts=toggle("Desktop alerts");
 let info={},track={},busy=false,disposed=false,token=null,expiry,lastEvents="";
 notice.setAttribute("role","status");
 summary.append(badge);
 audio.input.checked=Boolean(sound);desktopAlerts.input.checked=desktop;
 audio.input.onchange=async()=>{
   if(!audio.input.checked){sound?.close();sound=null;return}
   try{sound=new window.AudioContext();await sound.resume();chime()}
   catch{sound=null;audio.input.checked=false;notice.textContent="Audio is unavailable in this browser."}
 };
 desktopAlerts.input.onchange=async()=>{
   desktop=false;if(!desktopAlerts.input.checked)return;
   try{desktop=await window.Notification.requestPermission()==="granted"}catch{}
   desktopAlerts.input.checked=desktop;
   if(!desktop)notice.textContent="Desktop notifications are unavailable or blocked."
 };
 function discard(){clearTimeout(expiry);token=null;capture.replaceChildren()}
 function action(text,fn,cls=""){
   return button(text,async()=>{
     if(busy||disposed)return;
     busy=true;notice.textContent="";draw();
     try{await fn()}
     catch(e){notice.textContent=e.message}
     finally{await poll();if(!disposed){busy=false;draw();await refresh()}}
   },cls)
 }
 // Save only after explicit confirmation. Closing the panel releases the preview.
 const save=action("Save as my hand",async()=>{
   await api("enroll",{token});discard()
 },"primary");
 const sample=action("Check my hand",async()=>{
   discard();
   const result=await api("sample",{}),canvas=await diagnostic(result);
   if(disposed||!root.open||!info.frame_ready||track.enabled)return;
   token=result.token;
   const caption=E("p",(result.side?result.side+" hand · ":"")+result.reason);
   capture.append(canvas,caption);
   if(token)capture.append(save);
   capture.append(button("Discard",discard));
   expiry=setTimeout(discard,60000)
 });
 const reset=action("Reset profile",async()=>{
   if(!window.confirm("Delete both hand profiles, pending hand checks and Grinch activity?"))return;
   discard();await api("reset",{})
 },"danger");
 const arm=action("Arm Grinch mode",async()=>{
   const config={model:getModel(),background:background.input.checked,phone:phone.input.checked,consent:true};
   const prompt="Arm Grinch mode with "+config.model+"? Hand comparison runs locally. Each settled change sends two or three wardrobe photos, which may show hands, and garment references to the cloud. Confident removals and returns update availability."+
     (config.background?" Monitoring continues after you leave Scan or close this page until stopped or the server exits.":" Leaving Scan stops monitoring.")+
     (config.phone?" Generic alerts go to ntfy.sh.":"");
   if(!window.confirm(prompt))return;
   discard();
   if(config.background&&info.streaming)await stopPreview();
   if(disposed)return;
   await api("arm",config);
   if(disposed&&!config.background)await api("leave",{})
 },"primary");
 // Do not offer enrollment or cloud controls until local capabilities are known.
 sample.disabled=reset.disabled=arm.disabled=true;
 settings.hidden=arm.hidden=true;
 controls.append(sample,reset);settings.append(background.label,phone.label);
 const alerts=E("div","","grinch-controls");
 alerts.append(E("span","While this page is open","muted"),audio.label,desktopAlerts.label);
 root.append(summary,E("p","Check for an unfamiliar hand when clothing is removed. A mismatch can be a false alarm."),
   counts,guide,controls,capture,settings,alerts,arm,notice,activity);
 root.ontoggle=()=>{if(!root.open)discard()};
 section.append(root);

 // A correction references one event. Only an explicit owner confirmation can teach the profile.
 function eventRow(event){
   const row=E("div","","grinch-event"),options=E("div","","grinch-controls");
   const result={match:"Recognised",mismatch:"Unrecognised hand",uncertain:"Hand unclear"}[event.verdict];
   const feedback={mine:"That was me",other:"Wasn't me",dismiss:"Dismissed"}[event.feedback];
   row.append(E("strong",event.garment+" · "+result,event.verdict==="mismatch"&&!feedback?"warn":""),
     E("span",new Date(event.at).toLocaleString(),"muted"));
   if(feedback)row.append(E("span",feedback,"muted"));
   else{
     function choice(label,value){
       return action(label,async()=>{
         if(value==="mine"&&event.can_learn&&!window.confirm("Use this removal to update your hand profile?"))return;
         await api("feedback",{id:event.id,choice:value})
       })
     }
     options.append(choice("That was me","mine"),choice("Wasn't me","other"),choice("Dismiss","dismiss"));
     row.append(options)
   }
   return row
 }
 function draw(){
   if(!state||disposed)return;
   const {armed,ready,detector,minimum,counts:totals}=state;
   const tracking=track.enabled||track.processing||armed;
   badge.textContent=armed?"Armed":ready?"Ready":"Set up";
   counts.textContent="Left hand  "+totals.left+" / "+minimum+"     ·     Right hand  "+totals.right+" / "+minimum;
   guide.textContent=!detector?"Install Grinch tools — docs/GRINCH.md":
     armed?"Use Stop Grinch mode above to disarm.":tracking?"Stop regular tracking to set up Grinch mode.":
     !info.connected?"Connect the camera to start.":!ready?"Preview one hand at a time. Vary your reach and grip, then save each clear view. Only hand measurements are saved locally.":
     !cloud?"Try Check my hand locally. Enable cloud tracking for automatic removals.":"Try Check my hand locally or arm Grinch mode to monitor removals.";
   sample.disabled=busy||tracking||!info.frame_ready||!detector;
   save.disabled=sample.disabled||!token;
   reset.disabled=busy||tracking||!(totals.left||totals.right||state.events.length||token||state.error);
   settings.hidden=!cloud||armed;phone.label.hidden=!state.phone;
   if(!state.phone)phone.input.checked=false;
   arm.hidden=!cloud||armed;
   arm.disabled=busy||tracking||!detector||!ready||!info.connected||(!background.input.checked&&!info.frame_ready);
   if(tracking||!info.frame_ready)discard();
   // Preserve focus and avoid rerendering action buttons on identical polls.
   const signature=JSON.stringify(state.events);
   if(lastEvents!==signature){
     lastEvents=signature;activity.replaceChildren();
     if(state.events.length)activity.append(E("h3","Recent removals"),...state.events.map(eventRow))
   }
 }
 background.input.onchange=draw;
 current={draw,refresh};draw();poll();
 return {
   update(camera,tracking){info=camera;track=tracking;draw()},
   dispose(){disposed=true;discard();if(current?.draw===draw)current=null}
 }
}
window.Grinch={mount};
poll();setInterval(poll,2500)
})();
