"use strict";
const vm=require("node:vm"),fs=require("node:fs"),assert=require("node:assert/strict"),path=require("node:path");
class Element {
 constructor(tag){this.tag=tag;this.children=[];this.textContent="";this.className="";this.classList={toggle(){}};this.dataset={};this.style={};this.value="";this.hidden=false;this.disabled=false;}
 append(...children){this.children.push(...children)}
 replaceChildren(...children){this.children=children}
 setAttribute(key,value){this[key]=value}
 removeAttribute(key){delete this[key]}
}
function find(root,test){if(test(root))return root;for(const child of root.children||[]){const found=find(child,test);if(found)return found}}
const byText=(root,text)=>find(root,node=>node.textContent===text);
const byLabel=(root,text)=>byText(root,text)?.children.find(n=>n.tag==="input"||n.tag==="select");
const flush=()=>new Promise(resolve=>setImmediate(resolve));
(async()=>{
 const panel=new Element("section"),mode=new Element("span"),msg=new Element("div");
 const nav=["outfit","catalog","scan"].map(tab=>{let el=new Element("button");el.dataset.tab=tab;return el});
 const [outfitTab,catalogTab,scanTab]=nav;
 const nodes={"#panel":panel,"#mode":mode,"#message":msg,"#add":new Element("button")},requests=[];
 const state={areas:[],garments:[],reviews:[],suggestions:[],favorites:[],plans:[],history:[]};
 let live={connected:false,streaming:false,frame_ready:false,error:null},tracking={enabled:false,processing:false,message:"Tracking stopped",frame_count:0,event_id:null,result:null};
 let consent=false,question="",revoked=[],timers=new Map(),configuredModel="gpt-6.1-terra",configuredConfidence=.975,finishRecommendation;
 const context=vm.createContext({
  window:{confirm:text=>{question=text;return consent}},location:{port:"8001"},
  document:{querySelector:s=>nodes[s],querySelectorAll:()=>nav,createElement:tag=>new Element(tag)},
  FormData:class{append(key,value){this[key]=value}},
  Option:class{constructor(text,value){this.textContent=text;this.value=value}},
  URL:{createObjectURL:()=>"blob:illustration",revokeObjectURL:url=>revoked.push(url)},
  console,setInterval:(fn,ms)=>{timers.set(ms,fn);return ms},clearInterval:ms=>timers.delete(ms),
  fetch:async(url,opts={})=>{
   requests.push({url,body:opts.body,method:opts.method});let value=structuredClone(state);
   if(url==="/health")value={mode:configuredModel?"cloud":"offline",model:configuredModel,track_limit:12,track_confidence:configuredConfidence};
   if(url==="/api/garments/preview")return {ok:true,blob:async()=>({})};
   if(url==="/api/recommend")return {ok:true,json:()=>new Promise(resolve=>{finishRecommendation=resolve})};
   if(url==="/api/garments/import-references"){
    state.garments.push({id:"shirt1",category:"shirt",color:"Plaid",availability:"available",ref:"images/shirt.jpg",art:"images/shirt.png"});
    value=structuredClone(state)
   }
   if(url==="/api/garments/shirt1/tracking-reference"){state.garments[0].learned=1;value={ok:true}}
   if(url==="/api/garments/shirt1/availability"){state.garments[0].availability=opts.body.available==="true"?"available":"out";value={ok:true}}
   if(url==="/api/live-camera/connect"){live={connected:true,streaming:false,frame_ready:false,error:null};value={...live}}
   if(url==="/api/live-camera/status")value={...live};
   if(url==="/api/live-camera/stop"){live.streaming=false;live.frame_ready=false;tracking.enabled=false;value={...live}}
   if(url==="/api/live-camera/disconnect"){live.connected=false;value={...live}}
   if(url==="/api/live-camera/tracking")value={...tracking};
   if(url==="/api/live-camera/tracking/start"){
    tracking={enabled:true,...JSON.parse(opts.body),message:"Monitoring",event_id:null,frame_count:0,result:null};
    value={...tracking}
   }
   if(url==="/api/live-camera/tracking/baseline"){
    Object.assign(tracking,{motion:{baseline_ready:false},event_id:null,result:null,frame_count:0});
    value={...tracking}
   }
   if(url==="/api/live-camera/tracking/stop"){tracking.enabled=false;value={...tracking}}
   // Resolve simulated reviews without accessing the camera or a provider.
   if(url.startsWith("/api/live-camera/tracking/reviews/")){
    const {action,garment_id}=JSON.parse(opts.body);
    if(action!=="dismiss")state.garments.find(g=>g.id===garment_id).availability=action==="remove"?"out":"available";
    state.tracking_reviews=state.tracking_reviews.filter(r=>r.event_id!==url.split("/").pop());
    if(url.endsWith("/"+tracking.event_id))tracking.result={status:action==="remove"?"removed":action==="return"?"returned":"dismissed",reason:"Resolved",garment_id};
    value={ok:true}
   }
   return {ok:true,json:async()=>value}
  }
 });
 const html=fs.readFileSync(path.join(__dirname,"../static/index.html"),"utf8");
 assert.deepEqual([...html.matchAll(/data-tab="([^"]+)"/g)].map(m=>m[1]),["outfit","catalog","scan"]);
 vm.runInContext(fs.readFileSync(path.join(__dirname,"../static/app.js"),"utf8"),context);
 await flush();assert.equal(mode.textContent,"Cloud · gpt-6.1-terra");
 assert.equal(panel.children[0].textContent,"Put a look together.");
 nodes["#add"].onclick();const front=byLabel(panel,"Front photo");front.files=[{size:800}];await front.onchange();
 assert.equal(byText(panel,"Add to wardrobe").disabled,false);
 await catalogTab.onclick();assert.deepEqual(revoked,["blob:illustration"]);
 await byText(panel,"Load reference shirts").onclick();assert(byText(panel,"Available"));
 const alternate=byLabel(panel,"Alternate photo");alternate.files=[{size:900}];
 await byText(panel,"Save reference photo").onclick();assert(byText(panel,"1 confirmed alternate view(s)"));
 assert(requests.some(r=>r.url==="/api/garments/shirt1/tracking-reference"));
 await scanTab.onclick();await flush();assert(byText(panel,"Live wardrobe camera"));
 assert(!byText(panel,"Actual outcome"));assert(!byText(panel,"Score trial"));
 const address=byLabel(panel,"Camera IPv4");address.value="192.168.0.200";
 await byText(panel,"Connect & preview").onclick();
 const image=find(panel,n=>n.alt==="Live wardrobe camera feed");assert(image.src.startsWith("/api/live-camera/stream?"));
 live.streaming=true;live.frame_ready=true;live.last_frame_at=new Date().toISOString();
 await timers.get(1000)();
 // Keep a configured override while offering both requested model choices.
 const arm=byText(panel,"Start tracking"),model=byLabel(panel,"Tracking model");
 const confidence=byLabel(panel,"Auto-update confidence"),retake=byText(panel,"Retake baseline");
 assert(!arm.disabled);assert.equal(model.value,"gpt-6.1-terra");
 assert.deepEqual(model.children.map(n=>n.value),["gpt-6.1-terra","gpt-6.2-sol","gpt-6.3-astra"]);
 // A custom server cutoff is never silently rounded down to a preset.
 assert.equal(confidence.value,"0.975");assert(retake.disabled);
 assert.deepEqual(confidence.children.map(n=>n.textContent),["80%","85%","90%","95%","97.5%"]);
 await arm.onclick();assert(question.includes("gpt-6.1-terra")&&question.includes("97.5%"));
 assert(!requests.some(r=>r.url==="/api/live-camera/tracking/start"));
 model.value="gpt-6.2-sol";model.onchange();
 consent=true;await arm.onclick();assert(tracking.enabled);assert(image.src);
 assert(question.includes("gpt-6.2-sol")&&question.includes("removals")&&question.includes("returns"));
 assert(question.includes("changed-region close-ups")&&question.includes("alternate views"));
 assert(question.includes("both the garment match and change evidence")&&question.includes("97.5%"));
 assert.equal(tracking.model,"gpt-6.2-sol");assert.equal(tracking.confidence,.975);
 assert(model.disabled&&confidence.disabled&&retake.disabled);assert(byText(panel,"Acquiring baseline"));
 await byText(panel,"Stop tracking").onclick();assert(!model.disabled&&!confidence.disabled);
 model.value="gpt-6.3-astra";model.onchange();confidence.value="0.9";await arm.onclick();
 assert(question.includes("gpt-6.3-astra"));assert.equal(tracking.model,"gpt-6.3-astra");assert(model.disabled);
 assert(question.includes("90%"));assert.equal(tracking.confidence,.9);
 assert.equal(mode.textContent,"Cloud · gpt-6.3-astra");
 // Retaking is a local operation that needs a fresh, locked view and idle tracker.
 tracking.motion={baseline_ready:true};tracking.confidence=.95;
 await timers.get(1000)();assert.equal(confidence.value,"0.95");assert(!retake.disabled);assert(byText(panel,"Baseline locked"));
 live.frame_ready=false;await timers.get(1000)();assert(retake.disabled);
 live.frame_ready=true;await timers.get(1000)();await retake.onclick();
 assert(retake.disabled);assert(byText(panel,"Acquiring baseline"));
 assert.deepEqual(requests.filter(r=>r.url==="/api/live-camera/tracking/baseline"),[{url:"/api/live-camera/tracking/baseline",method:"POST",body:"{}"}]);
 assert.equal(requests.filter(r=>r.url==="/api/live-camera/tracking/start").length,2);
 tracking.motion={baseline_ready:true,raw_change_percent:13.2,change_percent:1.1,shift_x:2,shift_y:1,stable_seconds:1.3,movement_seconds:0};
 await timers.get(1000)();assert(byText(panel,"Baseline locked · Image change: 13.2% raw / 1.1% after shake correction · Stable: 1.3 s · Motion: 0 s"));
 assert(!requests.some(r=>r.url==="/api/live-camera/snapshot"));
 Object.assign(tracking,{event_id:"test-event",frame_count:3,processing:true,result:null});
 await timers.get(1000)();assert(byText(panel,"Before")&&byText(panel,"Movement")&&byText(panel,"Settled change"));
 assert(retake.disabled&&confidence.disabled);assert(byText(panel,"Baseline locked"));
 assert(find(panel,n=>n.src==="/api/live-camera/tracking/frame/test-event/1"));
 state.garments[0].availability="out";
 tracking.processing=false;tracking.result={status:"removed",reason:"Plaid shirt marked unavailable.",garment_id:"shirt1",confidence:.98};
 await timers.get(1000)();assert(byText(panel,"Plaid shirt marked unavailable."));assert(byText(panel,"Unavailable"));assert(image.src);
 assert(byText(panel,"Model score · 98%"));
 // A two-picture return must show a settled image in the second position.
 state.garments[0].availability="available";
 Object.assign(tracking,{event_id:"return-event",frame_count:2,result:{status:"returned",reason:"Shirt returned.",garment_id:"shirt1"}});
 await timers.get(1000)();assert(byText(panel,"Before"));assert(!byText(panel,"Movement"));assert(byText(panel,"Available"));
 assert.equal(find(panel,n=>n.alt==="Settled change event frame").src,"/api/live-camera/tracking/frame/return-event/1");
 // A replacement baseline clears the old comparison and result immediately.
 await retake.onclick();assert(!byText(panel,"Before"));assert(!byText(panel,"Shirt returned."));
 assert(!find(panel,n=>n.alt==="Settled change event frame"));assert(byText(panel,"Acquiring baseline"));
 tracking.motion={baseline_ready:true};
 // An ambiguous event with no suggested identity must still surface in Wardrobe.
 const review={event_id:"pending",captured_at:new Date().toISOString(),reason:"Similar shirts",action:null,garment_id:null,candidates:["shirt1"]};
 state.tracking_reviews=[review];
 Object.assign(tracking,{event_id:review.event_id,result:{status:"review",reason:review.reason,garment_id:null,confidence:0}});
 await timers.get(1000)();assert.equal(catalogTab.textContent,"Wardrobe (1)");
 assert(byText(panel,"Model score · 0%"));assert(!byText(panel,"Suggested match"));
 assert(find(panel,n=>n.textContent.startsWith("Check pending changes")));assert(image.src);
 await byText(panel,"Review in Wardrobe").onclick();assert(!image.src);assert(!timers.has(1000));assert(!tracking.enabled);
 assert.equal(mode.textContent,"Cloud · gpt-6.1-terra");
 assert(byText(panel,"Pending changes"));assert(byText(panel,"Confirm change").disabled);
 const choice=byLabel(panel,"Garment");choice.value="shirt1";choice.onchange();
 assert(find(panel,n=>n.alt==="Front photo of Plaid shirt"));
 await byText(panel,"Confirm removal").onclick();
 assert.equal(catalogTab.textContent,"Wardrobe");assert(byText(panel,"Unavailable"));
 // Pending changes refresh even if the available catalog has not changed.
 state.tracking_reviews=[{...review,event_id:"put-back",action:"return",garment_id:"shirt1"}];
 await timers.get(3000)();await byText(panel,"Confirm return").onclick();assert(byText(panel,"Available"));
 state.tracking_reviews=[{...review,event_id:"dismiss-event"}];
 await timers.get(3000)();await byText(panel,"Dismiss").onclick();assert(byText(panel,"Available"));
 const resolutions=requests.filter(r=>r.url.startsWith("/api/live-camera/tracking/reviews/"));
 assert.deepEqual(resolutions.map(r=>[r.method,r.url.split("/").pop(),JSON.parse(r.body)]),[
   ["POST","pending",{action:"remove",garment_id:"shirt1"}],
   ["POST","put-back",{action:"return",garment_id:"shirt1"}],
   ["POST","dismiss-event",{action:"dismiss",garment_id:null}]
 ]);
 // A configured Sol server should show just two choices, and returning to Scan
 // should remember this page's selection. Offline mode never arms a request.
 configuredModel="gpt-6.2-sol";configuredConfidence=.85;
 await byText(panel,"Mark unavailable").onclick();
 assert(byText(panel,"Unavailable"));await byText(panel,"Mark available").onclick();assert(byText(panel,"Available"));
 await outfitTab.onclick();assert(byText(panel,"shirt"));
 await scanTab.onclick();await flush();
 const nextModel=byLabel(panel,"Tracking model");
 const nextConfidence=byLabel(panel,"Auto-update confidence");
 assert.equal(nextConfidence.value,"0.85");assert.equal(nextConfidence.children.length,4);
 assert.deepEqual(nextModel.children.map(n=>n.value),["gpt-6.2-sol","gpt-6.3-astra"]);
 assert.equal(nextModel.value,"gpt-6.3-astra");
 assert(!byText(panel,"Review in Wardrobe"));
 // Scan must distinguish a tentative identity from a completed inventory update.
 await byText(panel,"Start tracking").onclick();
 state.tracking_reviews=[{...review,event_id:"tentative",garment_id:"shirt1"}];
 Object.assign(tracking,{event_id:"tentative",frame_count:2,result:{status:"review",reason:"Check removal",garment_id:"shirt1",confidence:.85,identity_confidence:.98,change_confidence:.85,model_reason:"Plaid but motion unclear"}});
 await timers.get(1000)();assert(byText(panel,"Suggested match"));assert(byText(panel,"Garment match: 98% · Change evidence: 85%"));assert(byText(panel,"Vision: Plaid but motion unclear"));
 assert(find(panel,n=>n.src==="/images/shirt.jpg"));assert(byText(panel,"Plaid shirt"));assert(byText(panel,"Available"));
 // Confirm the proposed garment directly from Scan without stopping live tracking.
 await byText(panel,"Confirm removal").onclick();
 assert(tracking.enabled);assert(byText(panel,"Unavailable"));assert.equal(catalogTab.textContent,"Wardrobe");
 // Leaving before a second analysis completes must not strand a stale item
 // in the builder or wipe edits when the inventory update arrives.
 state.garments[0].availability="available";
 Object.assign(tracking,{event_id:"late",processing:true,enabled:false,result:null});await timers.get(1000)();assert(nextModel.disabled&&nextConfidence.disabled);
 await outfitTab.onclick();assert(!tracking.enabled);assert(byText(panel,"shirt"));
 const draft=find(panel,n=>n["aria-label"]==="Favorite name"),occasion=byLabel(panel,"Occasion");
 draft.value="Weekend";occasion.value="Lunch";
 const recommendation=byText(panel,"Generate").onclick();await flush();
 tracking.processing=false;state.garments[0].availability="out";state.tracking_reviews=[];
 await timers.get(3000)();assert(byText(panel,"No available tops"));assert.equal(catalogTab.textContent,"Wardrobe");
 finishRecommendation({outfits:[{ids:["shirt1"],reason:"Stale look"}]});await recommendation;
 assert(!byText(panel,"Stale look"));
 state.tracking_reviews=[review];await timers.get(3000)();assert.equal(catalogTab.textContent,"Wardrobe (1)");
 state.garments[0].availability="available";state.tracking_reviews=[];await timers.get(3000)();assert(byText(panel,"shirt"));
 assert.equal(find(panel,n=>n["aria-label"]==="Favorite name").value,"Weekend");
 assert.equal(byLabel(panel,"Occasion").value,"Lunch");
 await catalogTab.onclick();configuredModel=null;
 await byText(panel,"Mark unavailable").onclick();await scanTab.onclick();await flush();
 assert.equal(mode.textContent,"Local mode");assert(!byLabel(panel,"Tracking model"));assert(byText(panel,"Start tracking").disabled);
 console.log("PASS: three tabs, enrollment, model and confidence selection, tracking consent, baseline lock and retake, pairs and triplets, removals, returns, confirmations, corrections and preview cleanup");
})().catch(error=>{console.error(error);process.exitCode=1});
