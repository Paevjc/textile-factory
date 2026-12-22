"use strict";
const vm=require("node:vm"),fs=require("node:fs"),assert=require("node:assert/strict");
const {webcrypto}=require("node:crypto"),path=require("node:path");
class Element {
  constructor(tag){this.tag=tag;this.children=[];this.textContent="";this.className="";this.classList={toggle(){}};this.dataset={};this.style={};this.value="";this.hidden=false;this.disabled=false;}
  append(...children){this.children.push(...children)}
  replaceChildren(...children){this.children=children}
  setAttribute(key,value){this[key]=value}
  removeAttribute(key){delete this[key]}
}
function byText(root,text){
  if(root.textContent===text)return root;
  for(const node of root.children||[]){const found=byText(node,text);if(found)return found}
}
function byLabel(root,text){
  const label=byText(root,text);
  assert(label,"missing label "+text);return label.children.find(n=>n.tag==="input"||n.tag==="select");
}
async function flush(){await new Promise(resolve=>setImmediate(resolve))}
(async()=>{
 const panel=new Element("section"),mode=new Element("span"),msg=new Element("div");
 const nav=["catalog","scan","reviews","outfit","today","planner","history"].map(tab=>{let el=new Element("button");el.dataset.tab=tab;return el});
 const nodes={"#panel":panel,"#mode":mode,"#message":msg},requests=[];
 const state={areas:[{id:"rail",name:"Main rail",visible:1},{id:"drawer",name:"Drawer",visible:0}],garments:[],reviews:[],suggestions:[],favorites:[],plans:[],history:[]};
 // Only the camera-visible rail is returned by the motion service.
 const rail={area_id:"rail",name:"Main rail",enabled:false,event_count:0,last_event_at:null,last_frame_count:0,last_status:null};
 const motion={can_manage:true,lan_required:true,areas:[rail]},events={};
 let cloud=false,consent=false,question="";
 const browser={
   confirm:text=>{question=text;return consent},
   addEventListener:(type,fn)=>events[type]=fn,
   removeEventListener:type=>delete events[type]
 };
 let live={connected:false,area_id:null,streaming:false,frame_ready:false,error:null},timer,checkCounts;
 let counts={reviews:0,selections:0};
 const context=vm.createContext({
   window:browser,location:{port:"8123"},
   document:{querySelector:s=>nodes[s],createElement:tag=>new Element(tag),querySelectorAll:()=>nav},
   Option:class{constructor(text,value){this.textContent=text;this.value=value}},
   FormData:class{},crypto:webcrypto,console,
   // Exercise each timer independently without relying on wall time.
   setInterval:(fn,ms)=>{if(ms===15000)checkCounts=fn;else timer=fn;return ms},
   clearInterval:ms=>{if(ms===1500)timer=null},
   fetch:async(url,opts={})=>{
     requests.push({url,body:opts.body,method:opts.method});
     let value=structuredClone(state);
     if(url==="/health")value={mode:cloud?"cloud":"offline"};
     if(url==="/api/motion/notifications"){
       if(!counts)throw Error("offline");
       value=counts;
     }
     if(url==="/api/motion")value=structuredClone(motion);
     if(url==="/api/motion/rail/enable"){rail.enabled=true;value={token:"test-pairing-value",path:"/api/camera/rail/events"}}
     if(url==="/api/motion/rail/disable"){rail.enabled=false;value={ok:true}}
     if(url==="/api/live-camera/status")value={...live};
     if(url==="/api/live-camera/connect"){live={connected:true,area_id:"rail",streaming:false,frame_ready:false,error:null};value={...live}}
     if(url==="/api/live-camera/stop"){live.streaming=false;live.frame_ready=false;value={...live}}
     if(url==="/api/live-camera/snapshot")value={status:"processed"};
     if(url==="/api/live-camera/disconnect"){live.connected=false;value={...live}}
     return {ok:true,json:async()=>value};
   }
 });
 Object.defineProperty(context,"top",{value:{},configurable:false,writable:false});
 vm.runInContext(fs.readFileSync(path.join(__dirname,"../static/app.js"),"utf8"),context);
 await flush();
 assert.equal(mode.textContent,"Offline demo");
 assert.equal(panel.children[0].textContent,"Wardrobe catalog");
 assert.equal(nav[2].textContent,"Review");
 assert.equal(nav[4].textContent,"Today's outfit");
 nav[1].onclick();await flush();
 assert(byText(panel,"Live wardrobe camera"));
 assert(byText(panel,"Automatic cameras"));
 const motionPanel=panel.children[0];
 assert(!byText(motionPanel,"Drawer"));
 assert(byText(motionPanel,"No events yet"));
 assert(byText(motionPanel,"Offline mode queues camera events for manual review. Photos stay local."));
 const address=byLabel(panel,"Camera IPv4"),area=byLabel(panel,"Camera-visible area");
 address.value="192.168.0.200";area.value="rail";
 assert.equal(area.children.filter(x=>x.value==="drawer").length,0);
 await byText(panel,"Connect & preview").onclick();
 const camera=panel.children.find(n=>n.className==="camera-panel"),viewport=camera.children.find(n=>n.className==="camera-viewport"),image=viewport.children.find(n=>n.tag==="img");
 assert(image.src.startsWith("/api/live-camera/stream?"));
 live.streaming=true;live.frame_ready=true;live.last_frame_at=new Date().toISOString();
 await timer();
 const capture=byText(panel,"Capture & process");
 assert.equal(capture.disabled,false);
 await capture.onclick();
 assert.equal(requests.filter(r=>r.url==="/api/live-camera/snapshot").length,1);
 assert(image.src.startsWith("/api/live-camera/stream?"),"capture must not rerender the preview");
 assert.equal(requests.filter(r=>r.url==="/api/live-camera/connect").length,1);

 // Only fetch counts while visible. Avoid touching the preview or displaying polling errors.
 const total=requests.length;
 context.document.hidden=true;await checkCounts();
 assert.equal(requests.length,total);
 context.document.hidden=false;counts={reviews:2,selections:1};await checkCounts();
 assert.deepEqual(requests.slice(total).map(r=>r.url),["/api/motion/notifications"]);
 assert.equal(nav[2].textContent,"Review (2)");
 assert.equal(nav[4].textContent,"Today's outfit (1)");
 const priorMessage=msg.textContent;
 counts=null;await checkCounts();
 assert.equal(msg.textContent,priorMessage);
 assert.equal(nav[2].textContent,"Review (2)");
 assert(image.src.startsWith("/api/live-camera/stream?"));
 assert.equal(byLabel(panel,"Camera IPv4"),address);

 // Pair, refresh and revoke without replacing the active preview or storing the token.
 const enable=byText(panel,"Enable uploads");
 await Promise.all([enable.onclick(),enable.onclick()]);
 assert.deepEqual(requests.filter(r=>r.url.endsWith("/enable")),[{url:"/api/motion/rail/enable",method:"POST",body:undefined}]);
 assert(byText(panel,"http://<LAN-IP>:8123/api/camera/rail/events"));
 const secret=byText(panel,"test-pairing-value");assert(secret);
 Object.assign(rail,{event_count:1,last_event_at:new Date().toISOString(),last_status:"processed",last_frame_count:2});
 await byText(panel,"Refresh cameras").onclick();
 assert(byText(panel,"test-pairing-value"));
 assert(byText(panel,"1 event · Latest event processed · 2 photos · "+new Date(rail.last_event_at).toLocaleString()));
 assert(image.src.startsWith("/api/live-camera/stream?"),"camera refresh must preserve the live stream");
 byText(panel,"Hide token").onclick();
 assert.equal(secret.textContent,"");
 await byText(panel,"Refresh cameras").onclick();
 assert(!byText(panel,"test-pairing-value"));
 await byText(panel,"Disable uploads").onclick();
 assert.deepEqual(requests.at(-1),{url:"/api/motion/rail/disable",method:"POST",body:undefined});
 assert.equal(rail.enabled,false);

 // Consent is explicit in cloud mode. A declined prompt never provisions the area.
 cloud=true;
 await byText(panel,"Enable uploads").onclick();
 assert.equal(rail.enabled,false,"a server restart must not silently enable cloud uploads");
 await byText(panel,"Refresh cameras").onclick();
 await byText(panel,"Enable uploads").onclick();
 assert(question.includes("Astra")&&question.includes("Main rail"));
 assert.equal(rail.enabled,false);
 consent=true;
 await byText(panel,"Enable uploads").onclick();
 assert(byText(panel,"test-pairing-value"));
 await byText(panel,"Stop preview").onclick();
 assert.equal(image.src,undefined);
 assert.equal(image.hidden,true);
 await byText(panel,"Start preview").onclick();
 assert(image.src.startsWith("/api/live-camera/stream?"));
 await nav[0].onclick();
 assert.equal(image.src,undefined);
 assert.equal(timer,null);
 assert.equal(secret.textContent,"","navigation must erase even the detached token node");
 assert(!events.pagehide);
 assert.equal(panel.children[0].textContent,"Wardrobe catalog");

 // Remote viewers can refresh status, but cannot retrieve tokens or change consent.
 motion.can_manage=false;motion.lan_required=false;
 nav[1].onclick();await flush();
 assert(byText(panel,"Enabled"));
 assert(!byText(panel,"test-pairing-value"));
 assert(!byText(panel,"Disable uploads")&&!byText(panel,"Enable uploads"));
 assert(byText(panel,"Refresh cameras"));
 nav[0].onclick();

 // A late response after pagehide must never restore the token on a cached page.
 motion.can_manage=true;rail.enabled=false;
 nav[1].onclick();await flush();
 const fetch=context.fetch;
 let resume;
 context.fetch=async(url,opts)=>{
   if(url.endsWith("/enable"))await new Promise(resolve=>resume=resolve);
   return fetch(url,opts);
 };
 const pairing=byText(panel,"Enable uploads").onclick();await flush();
 events.pagehide();resume();await pairing;
 assert(rail.enabled);
 assert(!byText(panel,"test-pairing-value"));

 // Simulate events arriving while Scan is open. Offline review reuses the final image.
 const proposal={action:"review",confidence:0,count:null,candidates:[],reason:"Check the rail"};
 const before="images/before.jpg",after="images/after.jpg",movement="images/moving.jpg";
 const review={area_id:"rail",captured_at:"2026-01-04T09:42:00Z",proposal};
 state.reviews.push(
   {...review,id:"two",ref:after,motion_frames:[before,after]},
   {...review,id:"three",ref:"images/crop.jpg",motion_frames:[before,movement,after]},
   {...review,id:"manual",ref:"images/manual.jpg",motion_frames:null}
 );
 await nav[2].onclick();
 const [two,three,manual]=panel.children.filter(node=>node.tag==="article");
 assert(byText(two,"Main rail · "+new Date(review.captured_at).toLocaleString()));
 const evidence=card=>card.children.find(node=>node.className==="motion-frames");
 const frames=card=>evidence(card).children.map(fig=>[fig.children[0].textContent,fig.children[1].src]);
 assert.deepEqual(frames(two),[["Before","/"+before],["After","/"+after]]);
 assert(!two.children.some(n=>n.tag==="img"),"the final view should appear only once");
 assert.deepEqual(frames(three),[["Before","/"+before],["Movement","/"+movement],["After","/"+after],["Detail","/images/crop.jpg"]]);
 assert(!evidence(manual));
 assert.equal(manual.children[0].src,"/images/manual.jpg");
 assert.equal(nav[2].textContent,"Review (3)");

 // Returning to Scan while Review is loading should keep the new viewer mounted.
 const opening=nav[2].onclick();
 nav[1].onclick();await opening;await flush();
 assert(byText(panel,"Automatic cameras"));assert(timer);
 // Fresh inventory is loaded when a tab is opened, never mid-edit during a poll.
 state.garments.push({id:"shirt1",category:"shirt",color:"blue",availability:"available"});
 await nav[0].onclick();
 assert(byText(panel,"blue shirt (shirt1)"));
 state.garments.push({id:"shirt2",category:"shirt",color:"white",availability:"available"});
 await nav[3].onclick();
 assert(byLabel(panel,"Top").children.some(option=>option.value==="shirt2"));
 const draft=byLabel(panel,"Save name");draft.value="Office";
 counts={reviews:0,selections:1};await checkCounts();
 assert.equal(byLabel(panel,"Save name"),draft);
 assert.equal(draft.value,"Office");
 assert.equal(nav[2].textContent,"Review");
 const suggestion={selection_at:review.captured_at,ids:["shirt1"]};
 state.suggestions.push({...suggestion,id:"a",kind:"selection"},{...suggestion,id:"b",kind:"recommendation"});
 await nav[4].onclick();
 assert.equal(byLabel(panel,"Suggestion").children.length,3);
 assert.equal(nav[4].textContent,"Today's outfit (1)","recommendations should stay out of the badge");
 state.suggestions.shift();
 state.favorites.push({id:"one",name:"Saved look",ids:["shirt1"]});state.garments[0].availability="out";
 await nav[5].onclick();
 assert(byText(panel,"Saved look"));assert(byText(panel,"out"));
 assert.equal(nav[4].textContent,"Today's outfit");
 console.log("PASS: simulated preview, snapshots, pairing, cloud consent, review sequences, passive counts and fresh inventory");
})().catch(err=>{console.error(err);process.exitCode=1});
