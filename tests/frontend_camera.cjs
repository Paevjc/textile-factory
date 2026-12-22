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
  const nodes={"#panel":panel,"#mode":mode,"#message":msg,"#add":new Element("button")},requests=[];
 const state={areas:[{id:"rail",name:"Main rail",visible:1},{id:"drawer",name:"Drawer",visible:0}],garments:[],reviews:[],suggestions:[],favorites:[],plans:[],history:[]};
 let live={connected:false,area_id:null,streaming:false,frame_ready:false,error:null},timer;
 const context=vm.createContext({
   document:{querySelector:s=>nodes[s],createElement:tag=>new Element(tag),querySelectorAll:()=>nav},
   Option:class{constructor(text,value){this.textContent=text;this.value=value}},
   FormData:class{},crypto:webcrypto,setInterval:fn=>{timer=fn;return 1},clearInterval:()=>{timer=null},console,
   fetch:async(url,opts={})=>{
     requests.push({url,body:opts.body});
     let value=state;
     if(url==="/health")value={mode:"offline"};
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
  assert.equal(mode.textContent,"Local mode");
  assert.equal(panel.children[0].textContent,"Put a look together.");
  nav[0].onclick();
 assert.equal(panel.children[0].textContent,"Wardrobe catalog");
 nav[1].onclick();await flush();
 assert(byText(panel,"Live wardrobe camera"));
  const address=byLabel(panel,"Camera IPv4");
  address.value="192.168.0.200";
  assert(!byText(panel,"Camera-visible area"));
  assert(!byText(panel,"Area"));
  await byText(panel,"Connect & preview").onclick();
  assert.deepEqual(JSON.parse(requests.find(r=>r.url==="/api/live-camera/connect").body),{ip:address.value});
 const camera=panel.children[0],viewport=camera.children.find(n=>n.className==="camera-viewport"),image=viewport.children.find(n=>n.tag==="img");
 assert(image.src.startsWith("/api/live-camera/stream?"));
 live.streaming=true;live.frame_ready=true;live.last_frame_at=new Date().toISOString();
 await timer();
 const capture=byText(panel,"Capture & process");
 assert.equal(capture.disabled,false);
 await capture.onclick();
 assert.equal(requests.filter(r=>r.url==="/api/live-camera/snapshot").length,1);
 assert(image.src.startsWith("/api/live-camera/stream?"),"capture must not rerender the preview");
 assert.equal(requests.filter(r=>r.url==="/api/live-camera/connect").length,1);
 await byText(panel,"Stop preview").onclick();
 assert.equal(image.src,undefined);
 assert.equal(image.hidden,true);
 await byText(panel,"Start preview").onclick();
 assert(image.src.startsWith("/api/live-camera/stream?"));
 nav[0].onclick();
 assert.equal(image.src,undefined);
 assert.equal(timer,null);
 assert.equal(panel.children[0].textContent,"Wardrobe catalog");
 console.log("PASS: simulated frontend camera connect, preview, snapshot, stop, restart and navigation cleanup");
})().catch(err=>{console.error(err);process.exitCode=1});
