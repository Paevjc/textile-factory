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
function findNode(root,test){
  if(test(root))return root;
  for(const node of root.children||[]){const found=findNode(node,test);if(found)return found}
}
const byText=(root,text)=>findNode(root,node=>node.textContent===text);
const byAria=(root,text)=>findNode(root,node=>node["aria-label"]===text);
function byLabel(root,text){
  const label=byText(root,text);
  assert(label,"missing label "+text);return label.children.find(n=>n.tag==="input"||n.tag==="select");
}
async function flush(){await new Promise(resolve=>setImmediate(resolve))}
(async()=>{
 const panel=new Element("section"),mode=new Element("span"),msg=new Element("div");
 const nav=["outfit","catalog","scan","reviews","today","planner","history"].map(tab=>{let el=new Element("button");el.dataset.tab=tab;return el});
 const [outfitTab,catalogTab,scanTab,reviewTab,todayTab,plannerTab]=nav;
 const nodes={"#panel":panel,"#mode":mode,"#message":msg,"#add":new Element("button")},requests=[];
 const revoked=[];
 const state={areas:[{id:"auto",name:"Wardrobe",visible:1},{id:"rail",name:"Main rail",visible:1},{id:"drawer",name:"Drawer",visible:0}],garments:[],reviews:[],suggestions:[],favorites:[],plans:[],history:[]};
 // Keep the original rail endpoint available for a second camera.
 const rail={area_id:"rail",name:"Main rail",enabled:false,event_count:0,last_event_at:null,last_frame_count:0,last_status:null};
 const wardrobe={...rail,area_id:"auto",name:"Wardrobe"};
 const motion={can_manage:true,lan_required:true,areas:[rail,wardrobe]},events={};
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
   document:{querySelector:s=>nodes[s],querySelectorAll:()=>nav,createElement:tag=>{
     const node=new Element(tag);
     if(tag==="canvas")node.getContext=()=>({drawImage(){},getImageData:()=>({data:new Uint8Array(60*45*4)})});
     return node;
   }},
   Option:class{constructor(text,value){this.textContent=text;this.value=value}},
   FormData:class{append(key,value){this[key]=value}},crypto:webcrypto,console,
   URL:{createObjectURL:()=>"blob:illustration",revokeObjectURL:url=>revoked.push(url)},
   // Exercise each timer independently without relying on wall time.
   setInterval:(fn,ms)=>{if(ms===15000)checkCounts=fn;else timer=fn;return ms},
   clearInterval:ms=>{if(ms===1500)timer=null},
   fetch:async(url,opts={})=>{
     requests.push({url,body:opts.body,method:opts.method});
     let value=structuredClone(state);
     if(url==="/health")value={mode:cloud?"cloud":"offline"};
     if(url==="/api/garments/preview")return {ok:true,blob:async()=>({})};
     if(url==="/api/motion/notifications"){
       if(!counts)throw Error("offline");
       value=counts;
     }
     if(url==="/api/motion")value=structuredClone(motion);
     if(url==="/api/areas"){
       const settings=JSON.parse(opts.body);
       state.areas.push({...settings,id:"third"});
       motion.areas.push({...rail,area_id:"third",name:settings.name,enabled:false});
       value={id:"third"};
     }
     if(url==="/api/motion/auto/enable"){wardrobe.enabled=true;value={token:"test-pairing-value",path:"/api/camera/auto/events"}}
     if(url==="/api/motion/auto/disable"){wardrobe.enabled=false;value={ok:true}}
     if(url==="/api/motion/rail/enable"){rail.enabled=true;value={token:"second-camera-test",path:"/api/camera/rail/events"}}
     if(url==="/api/live-camera/status")value={...live};
     if(url==="/api/live-camera/connect"){live={connected:true,area_id:"auto",streaming:false,frame_ready:false,error:null};value={...live}}
     if(url==="/api/live-camera/stop"){live.streaming=false;live.frame_ready=false;value={...live}}
     if(url==="/api/live-camera/snapshot")value={status:"processed"};
     if(url==="/api/live-camera/disconnect"){live.connected=false;value={...live}}
     return {ok:true,json:async()=>value};
   }
 });
 Object.defineProperty(context,"top",{value:{},configurable:false,writable:false});
 vm.runInContext(fs.readFileSync(path.join(__dirname,"../static/app.js"),"utf8"),context);
 await flush();
 assert.equal(mode.textContent,"Local mode");
 assert.equal(panel.children[0].textContent,"Put a look together.");
 // A single front image can generate a preview. Leaving Add releases its object URL.
 nodes["#add"].onclick();
 const front=byLabel(panel,"Front photo");
 assert(!front.multiple);
 assert(!byText(panel,"Where will you store it?"));
 front.files=[{size:800}];await front.onchange();
 assert(!("area_id" in requests.find(r=>r.url==="/api/garments/preview").body));
 assert.equal(byText(panel,"Add to wardrobe").disabled,false);
 await catalogTab.onclick();
 assert.deepEqual(revoked,["blob:illustration"]);
 assert.equal(panel.children[0].textContent,"Wardrobe catalog");
 assert(!byText(panel,"Add storage area"));
 assert.equal(reviewTab.textContent,"Review");
 assert.equal(todayTab.textContent,"Today");
 scanTab.onclick();await flush();
 assert(byText(panel,"Live wardrobe camera"));
 assert(byText(panel,"Automatic cameras"));
 const motionPanel=panel.children[0];
 assert(!byText(motionPanel,"Drawer"));
 assert(byAria(motionPanel,"Enable uploads for Wardrobe"));
 assert(!byText(motionPanel,"Camera 2")&&!byText(motionPanel,"Main rail"));
 assert(byText(motionPanel,"No events yet"));
 assert(byText(motionPanel,"Local mode suggests colour matches for review. Photos stay local."));
 const address=byLabel(panel,"Camera IPv4");
 address.value="192.168.0.200";
 assert(!byText(panel,"Camera-visible area"));
 assert(!byText(panel,"Area")&&!byText(panel,"Source"));
 await byText(panel,"Connect & preview").onclick();
 assert.deepEqual(JSON.parse(requests.find(r=>r.url==="/api/live-camera/connect").body),{ip:address.value});
 const camera=panel.children.find(n=>n.className==="camera-panel"),viewport=camera.children.find(n=>n.className==="camera-viewport"),image=viewport.children.find(n=>n.tag==="img");
 assert(image.src.startsWith("/api/live-camera/stream?"));
 live.streaming=true;live.frame_ready=true;live.last_frame_at=new Date().toISOString();
 image.naturalWidth=640;
 await timer();await timer();
 assert(byText(panel,"View steady"));
 assert(!requests.some(r=>r.url==="/api/live-camera/snapshot"));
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
 assert.equal(reviewTab.textContent,"Review (2)");
 assert.equal(todayTab.textContent,"Today (1)");
 const priorMessage=msg.textContent;
 counts=null;await checkCounts();
 assert.equal(msg.textContent,priorMessage);
 assert.equal(reviewTab.textContent,"Review (2)");
 assert(image.src.startsWith("/api/live-camera/stream?"));
 assert.equal(byLabel(panel,"Camera IPv4"),address);

 // Pair, refresh and revoke without replacing the active preview or storing the token.
 const enable=byText(panel,"Enable uploads");
 await Promise.all([enable.onclick(),enable.onclick()]);
 assert.deepEqual(requests.filter(r=>r.url.endsWith("/enable")),[{url:"/api/motion/auto/enable",method:"POST",body:undefined}]);
 assert(byText(panel,"http://<LAN-IP>:8123/api/camera/auto/events"));
 const secret=byText(panel,"test-pairing-value");assert(secret);
 Object.assign(wardrobe,{event_count:1,last_event_at:new Date().toISOString(),last_status:"processed",last_frame_count:2});
 await byText(panel,"Refresh cameras").onclick();
 assert(byText(panel,"test-pairing-value"));
 assert(byText(panel,"1 event · Latest event processed · 2 photos · "+new Date(wardrobe.last_event_at).toLocaleString()));
 assert(image.src.startsWith("/api/live-camera/stream?"),"camera refresh must preserve the live stream");
 byText(panel,"Hide token").onclick();
 assert.equal(secret.textContent,"");
 await byText(panel,"Refresh cameras").onclick();
 assert(!byText(panel,"test-pairing-value"));
 await byText(panel,"Disable uploads").onclick();
 assert.deepEqual(requests.at(-1),{url:"/api/motion/auto/disable",method:"POST",body:undefined});
 assert.equal(wardrobe.enabled,false);

 // Add cameras without a storage form. Reuse the first spare, then create a new endpoint.
 await byText(motionPanel,"Add camera").onclick();
 assert(byAria(motionPanel,"Enable uploads for Camera 2"));
 assert(!requests.some(r=>r.url==="/api/areas"));
 await byAria(motionPanel,"Enable uploads for Camera 2").onclick();
 assert(byText(panel,"http://<LAN-IP>:8123/api/camera/rail/events"));
 byText(panel,"Hide token").onclick();
 await byText(motionPanel,"Add camera").onclick();
 assert.deepEqual(JSON.parse(requests.find(r=>r.url==="/api/areas").body),{name:"Camera 3",kind:"other",visible:true});
 assert(byAria(motionPanel,"Enable uploads for Camera 3"));
 assert(rail.enabled&&!wardrobe.enabled);

 // Consent is explicit in cloud mode. A declined prompt never provisions the area.
 cloud=true;
 await byText(panel,"Enable uploads").onclick();
 assert.equal(wardrobe.enabled,false,"a server restart must not silently enable cloud uploads");
 await byText(panel,"Refresh cameras").onclick();
 await byText(panel,"Enable uploads").onclick();
 assert(question.includes("Astra")&&question.includes("Wardrobe"));
 assert.equal(wardrobe.enabled,false);
 consent=true;
 await byText(panel,"Enable uploads").onclick();
 assert(byText(panel,"test-pairing-value"));
 await byText(panel,"Stop preview").onclick();
 assert(!byText(panel,"View steady"));
 assert.equal(image.src,undefined);
 assert.equal(image.hidden,true);
 await byText(panel,"Start preview").onclick();
 assert(image.src.startsWith("/api/live-camera/stream?"));
 await catalogTab.onclick();
 assert.equal(image.src,undefined);
 assert.equal(timer,null);
 assert.equal(secret.textContent,"","navigation must erase even the detached token node");
 assert(!events.pagehide);
 assert.equal(panel.children[0].textContent,"Wardrobe catalog");

 // Remote viewers can refresh status, but cannot retrieve tokens or change consent.
 motion.can_manage=false;motion.lan_required=false;
 scanTab.onclick();await flush();
 assert(byText(panel,"Enabled"));
 assert(byText(panel,"Camera 2")&&byText(panel,"Camera 3"));
 assert(!byText(panel,"test-pairing-value"));
 assert(!byText(panel,"Disable uploads")&&!byText(panel,"Enable uploads"));
 assert(!byText(panel,"Add camera"));
 assert(byText(panel,"Refresh cameras"));
 catalogTab.onclick();

 // A late response after pagehide must never restore the token on a cached page.
 motion.can_manage=true;wardrobe.enabled=false;
 scanTab.onclick();await flush();
 const fetch=context.fetch;
 let resume;
 context.fetch=async(url,opts)=>{
   if(url.endsWith("/enable"))await new Promise(resolve=>resume=resolve);
   return fetch(url,opts);
 };
 const pairing=byText(panel,"Enable uploads").onclick();await flush();
 events.pagehide();resume();await pairing;
 assert(wardrobe.enabled);
 assert(!byText(panel,"test-pairing-value"));

 // Review a sequence, a crop and a manual scan with a separate latest frame.
 const proposal={action:"review",confidence:0,count:null,candidates:[],reason:"Check the rail"};
 const before="images/before.jpg",after="images/after.jpg",movement="images/moving.jpg";
 const review={area_id:"rail",captured_at:"2026-01-04T09:42:00Z",proposal};
 state.garments.push({id:"coat1",category:"jacket",color:"red",availability:"available",ref:"images/coat.jpg",art:"images/coat.png"});
 state.reviews.push(
   {...review,id:"two",ref:after,motion_frames:[before,after]},
   {...review,id:"three",ref:"images/crop.jpg",motion_frames:[before,movement,after],proposal:{...proposal,candidates:["coat1"]}},
   {...review,id:"manual",ref:"images/manual.jpg",latest:after,motion_frames:null}
 );
 await reviewTab.onclick();
 const [two,three,manual]=panel.children.filter(node=>node.tag==="article");
 assert(byText(two,"Camera 2 · "+new Date(review.captured_at).toLocaleString()));
 const evidence=card=>card.children.find(node=>node.className==="motion-frames"||node.className==="review-stills");
 const frames=card=>evidence(card).children.map(fig=>[fig.children[0].textContent,fig.children[1].src]);
 assert.deepEqual(frames(two),[["Before","/"+before],["After","/"+after]]);
 assert(!two.children.some(n=>n.tag==="img"),"the final view should appear only once");
 assert.deepEqual(frames(three),[["Before","/"+before],["Movement","/"+movement],["After","/"+after],["Detail","/images/crop.jpg"]]);
 assert.deepEqual(frames(manual),[["Sighting","/images/manual.jpg"],["Latest frame","/"+after]]);
 assert.equal(reviewTab.textContent,"Review (3)");

 // Learn only the labelled reference, and reset consent when the selection changes.
 const learning=(card,title)=>byLabel(card,"Learn this view (only if “"+title+"” clearly shows this item alone)");
 assert(learning(two,"After"));assert(learning(manual,"Sighting"));
 const learn=learning(three,"Detail");
 assert(byText(byText(three,"Detail"),"Reference"));
 assert(findNode(three,node=>node.src==="/images/coat.jpg"),"review must use the original photo");
 learn.checked=true;byText(three,"Select").onclick();
 assert.equal(learn.checked,false);
 learn.checked=true;await byText(three,"Confirm removed").onclick();
 const confirmation=requests.find(r=>r.url==="/api/reviews/three");
 assert.deepEqual(JSON.parse(confirmation.body),{action:"remove",garment_id:"coat1",learn:true});

 // Returning to Scan while Review is loading should keep the new viewer mounted.
 const opening=reviewTab.onclick();
 scanTab.onclick();await opening;await flush();
 assert(byText(panel,"Automatic cameras"));assert(timer);
 // Fresh inventory is loaded when a tab is opened, never mid-edit during a poll.
 state.garments.push({id:"shirt1",category:"shirt",color:"blue",availability:"available",ref:"images/top.jpg",art:"images/top.png"});
 await catalogTab.onclick();
 assert(byText(panel,"blue shirt (shirt1)"));
 state.garments.push({id:"shirt2",category:"shirt",color:"white",availability:"available"});
 await outfitTab.onclick();
 assert(byAria(panel,"white shirt (shirt2)"));
 assert(findNode(panel,node=>node.src==="/images/top.png"),"builder must use the illustration");
 const draft=byAria(panel,"Favorite name");draft.value="Office";
 counts={reviews:0,selections:1};await checkCounts();
 assert.equal(byAria(panel,"Favorite name"),draft);
 assert.equal(draft.value,"Office");
 assert.equal(reviewTab.textContent,"Review");
 const suggestion={selection_at:review.captured_at,ids:["shirt1"]};
 state.suggestions.push({...suggestion,id:"a",kind:"selection"},{...suggestion,id:"b",kind:"recommendation"});
 await todayTab.onclick();
 assert.equal(byLabel(panel,"Suggestion").children.length,3);
 assert.equal(todayTab.textContent,"Today (1)","recommendations should stay out of the badge");
 state.suggestions.shift();
 state.favorites.push({id:"one",name:"Saved look",ids:["shirt1"]});state.garments.find(g=>g.id==="shirt1").availability="out";
 await plannerTab.onclick();
 assert(byText(panel,"Saved look"));assert(byText(panel,"out"));
 assert.equal(todayTab.textContent,"Today");
 // The catalog and phone scan use the default wardrobe without naming any zones.
 state.garments[0].scene_hint="Folded on the left";
 await catalogTab.onclick();
 assert(byText(panel,"Last scan: Folded on the left"));
 await byText(panel,"Put away").onclick();
 assert.deepEqual(JSON.parse(requests.find(r=>r.url.endsWith("/put-away")).body),{});
 scanTab.onclick();await flush();
 byLabel(panel,"1–4 ordered photos").files=[{size:800}];
 await byText(panel,"Process photos").onclick();
 const scan=requests.find(r=>r.url==="/api/captures");
 assert.equal(scan.body.source,"phone");
 assert(!("area_id" in scan.body));
 console.log("PASS: simulated enrollment preview, outfit builder, live preview, snapshots, pairing, cloud consent, learning references, passive counts and fresh inventory");
})().catch(err=>{console.error(err);process.exitCode=1});
