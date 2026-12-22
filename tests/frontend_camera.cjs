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
 let consent=false,question="",revoked=[],timers=new Map();
 const context=vm.createContext({
  window:{confirm:text=>{question=text;return consent}},location:{port:"8001"},
  document:{querySelector:s=>nodes[s],querySelectorAll:()=>nav,createElement:tag=>new Element(tag)},
  FormData:class{append(key,value){this[key]=value}},
  Option:class{constructor(text,value){this.textContent=text;this.value=value}},
  URL:{createObjectURL:()=>"blob:illustration",revokeObjectURL:url=>revoked.push(url)},
  console,setInterval:(fn,ms)=>{timers.set(ms,fn);return ms},clearInterval:ms=>timers.delete(ms),
  fetch:async(url,opts={})=>{
   requests.push({url,body:opts.body,method:opts.method});let value=structuredClone(state);
   if(url==="/health")value={mode:"cloud",model:"gpt-6.1-terra",track_limit:12};
   if(url==="/api/garments/preview")return {ok:true,blob:async()=>({})};
   if(url==="/api/garments/import-references"){
    state.garments.push({id:"shirt1",category:"shirt",color:"Plaid",availability:"available",ref:"images/shirt.jpg",art:"images/shirt.png"});
    value=structuredClone(state)
   }
   if(url==="/api/garments/shirt1/availability"){state.garments[0].availability=opts.body.available==="true"?"available":"out";value={ok:true}}
   if(url==="/api/live-camera/connect"){live={connected:true,streaming:false,frame_ready:false,error:null};value={...live}}
   if(url==="/api/live-camera/status")value={...live};
   if(url==="/api/live-camera/stop"){live.streaming=false;live.frame_ready=false;tracking.enabled=false;value={...live}}
   if(url==="/api/live-camera/disconnect"){live.connected=false;value={...live}}
   if(url==="/api/live-camera/tracking")value={...tracking};
   if(url==="/api/live-camera/tracking/start"){tracking.enabled=true;tracking.message="Monitoring";value={...tracking}}
   if(url==="/api/live-camera/tracking/stop"){tracking.enabled=false;value={...tracking}}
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
 await scanTab.onclick();await flush();assert(byText(panel,"Live wardrobe camera"));
 assert(!byText(panel,"Actual outcome"));assert(!byText(panel,"Score trial"));
 const address=byLabel(panel,"Camera IPv4");address.value="192.168.0.200";
 await byText(panel,"Connect & preview").onclick();
 const image=find(panel,n=>n.alt==="Live wardrobe camera feed");assert(image.src.startsWith("/api/live-camera/stream?"));
 live.streaming=true;live.frame_ready=true;live.last_frame_at=new Date().toISOString();
 await timers.get(1000)();
 const arm=byText(panel,"Start removal tracking");assert(!arm.disabled);
 await arm.onclick();assert(question.includes("gpt-6.1-terra"));
 assert(!requests.some(r=>r.url==="/api/live-camera/tracking/start"));
 consent=true;await arm.onclick();assert(tracking.enabled);assert(image.src);
 tracking.motion={baseline_ready:true,raw_change_percent:13.2,change_percent:1.1,shift_x:2,shift_y:1,stable_seconds:1.3,movement_seconds:0};
 await timers.get(1000)();assert(byText(panel,"Baseline: Ready · Image change: 13.2% raw / 1.1% after shake correction · Stable: 1.3 s · Motion: 0 s"));
 assert(!requests.some(r=>r.url==="/api/live-camera/snapshot"));
 Object.assign(tracking,{event_id:"test-event",frame_count:3,processing:true,result:null});
 await timers.get(1000)();assert(byText(panel,"Before")&&byText(panel,"During")&&byText(panel,"After"));
 assert(find(panel,n=>n.src==="/api/live-camera/tracking/frame/test-event/1"));
 state.garments[0].availability="out";
 tracking.processing=false;tracking.result={status:"removed",reason:"Plaid shirt marked unavailable.",garment_id:"shirt1"};
 await timers.get(1000)();assert(byText(panel,"Plaid shirt marked unavailable."));assert(byText(panel,"Unavailable"));assert(image.src);
 await catalogTab.onclick();assert(!image.src);assert(!timers.has(1000));assert(!tracking.enabled);
 assert(byText(panel,"Unavailable"));await byText(panel,"Mark available").onclick();assert(byText(panel,"Available"));
 await outfitTab.onclick();assert(byText(panel,"shirt"));
 console.log("PASS: three tabs, enrollment, reference import, explicit tracking consent, Before/During/After, inventory refresh, manual recovery, preview cleanup");
})().catch(error=>{console.error(error);process.exitCode=1});
