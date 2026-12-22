"use strict";
// Exercise the Scan extension in isolation. No camera, network, OS alerts or real images.
const vm=require("node:vm"),fs=require("node:fs"),path=require("node:path"),assert=require("node:assert/strict");
class Element{
 constructor(tag){this.tag=tag;this.children=[];this.textContent="";this.hidden=false;this.checked=false}
 append(...nodes){this.children.push(...nodes)}
 after(node){this.next=node}
 replaceChildren(...nodes){this.children=nodes}
 setAttribute(key,value){this[key]=value}
 getContext(){
   return {drawImage(){},strokeRect(){},beginPath(){},arc(){},fill(){},stroke(){}}
 }
}
function find(root,test){
 if(test(root))return root;
 for(const child of root.children){const match=find(child,test);if(match)return match}
}
const text=(root,name)=>find(root,node=>node.textContent===name);
const toggle=(root,name)=>find(root,node=>node.tag==="label"&&node.children[1].textContent===name).children[0];
const flush=()=>new Promise(resolve=>setImmediate(resolve));
(async()=>{
 const nav=new Element("nav"),requests=[],alerts=[],confirmations=[];
 const state={armed:false,background:false,ready:false,detector:true,minimum:10,counts:{left:9,right:10},phone:true,events:[],error:null};
 const camera={connected:true,streaming:true,frame_ready:true};
 let tick,consent=false,stops=0;
 const context=vm.createContext({
   document:{head:new Element("head"),querySelector:()=>nav,createElement:t=>new Element(t)},
   window:{confirm:question=>{confirmations.push(question);return consent},Notification:class{
     static permission="granted";
     static requestPermission(){return "granted"}
     constructor(title,options){alerts.push({title,options})}
   }},
   Image:class{async decode(){this.naturalWidth=640;this.naturalHeight=480}},
   setInterval:fn=>{tick=fn},setTimeout(){},clearTimeout(){},
   fetch:async(url,options)=>{
     const payload=options.body&&JSON.parse(options.body);
     requests.push({url,payload});
     let body={};
     switch(url){
       case "/api/grinch/status":body=structuredClone(state);break;
       case "/api/grinch/sample":
         body={side:"left",token:"sample-id",reason:"Clear",points:Array(21).fill([.4,.5]),preview:"data:image/jpeg;base64,AA=="};
         break;
       case "/api/grinch/enroll":state.ready=true;state.counts.left++;break;
       case "/api/grinch/arm":state.armed=true;state.background=payload.background;break;
       case "/api/grinch/stop":state.armed=false;break;
       case "/api/grinch/feedback":state.events.find(e=>e.id===payload.id).feedback=payload.choice;break;
       case "/api/grinch/reset":state.counts={left:0,right:0};state.ready=false;state.events=[];break;
       default:throw Error("Unexpected endpoint "+url)
     }
     return {ok:true,json:async()=>body}
   }
 });
 vm.runInContext(fs.readFileSync(path.join(__dirname,"../static/grinch.js"),"utf8"),context);
 const section=new Element("article"),options={section,cloud:true,getModel:()=>"test-model",refresh:async()=>{},
   stopPreview:async()=>{stops++;camera.streaming=false;camera.frame_ready=false}};
 const page=context.window.Grinch.mount(options);
 const panel=section.children[0],banner=nav.next;
 panel.open=true;page.update(camera,{});await flush();
 // Taking a sample alone cannot train the profile.
 assert(text(panel,"Arm Grinch mode").disabled);
 await text(panel,"Check my hand").onclick();
 assert(find(panel,n=>n.tag==="canvas"));
 assert.equal(state.counts.left,9);
 await text(panel,"Save as my hand").onclick();
 assert.deepEqual(requests.find(r=>r.url.endsWith("/enroll")).payload,{token:"sample-id"});
 assert(!find(panel,n=>n.tag==="canvas"));
 const background=toggle(panel,"Keep monitoring after leaving Scan or closing this page");
 background.checked=true;background.onchange();
 toggle(panel,"Send generic alerts via ntfy.sh").checked=true;
 const desktop=toggle(panel,"Desktop alerts");desktop.checked=true;await desktop.onchange();
 // Refusing consent must leave the preview and paid tracker unchanged.
 await text(panel,"Arm Grinch mode").onclick();assert.equal(stops,0);assert(!state.armed);
 assert.match(confirmations[0],/cloud/);assert.match(confirmations[0],/ntfy/);
 consent=true;await text(panel,"Arm Grinch mode").onclick();
 assert.deepEqual(requests.find(r=>r.url.endsWith("/arm")).payload,{model:"test-model",consent:true,background:true,phone:true});
 assert.equal(stops,1);assert(!banner.hidden);
 // The page-wide warning survives leaving Scan. Only fresh mismatches trigger an OS alert.
 page.dispose();
 const event={id:"id",at:new Date().toISOString(),garment:"Test shirt",feedback:null,can_learn:true};
 state.events.unshift({...event,verdict:"uncertain"});await tick();assert.equal(alerts.length,0);
 state.events.unshift({...event,id:"new",verdict:"mismatch"});await tick();await tick();
 assert.equal(alerts.length,1);assert(!alerts[0].options.body.includes(event.garment));
 assert.match(find(banner,n=>n.role==="alert").textContent,/Test shirt/);
 await text(banner,"Stop Grinch mode").onclick();assert(!state.armed);assert(!banner.hidden);
 const other=new Element("article"),review=context.window.Grinch.mount({...options,section:other,cloud:false});
 review.update(camera,{});await flush();
 assert(text(other,"Arm Grinch mode").hidden);
 consent=false;await text(other,"That was me").onclick();assert(!state.events[0].feedback);
 consent=true;await text(other,"That was me").onclick();assert.equal(state.events[0].feedback,"mine");
 assert(banner.hidden);await text(other,"Reset profile").onclick();assert(!state.ready);assert.equal(state.events.length,0);
 review.dispose();
 // Switching away during preview shutdown must never start unattended tracking.
 state.ready=true;camera.streaming=true;
 const third=new Element("article");
 const late=context.window.Grinch.mount({...options,section:third,stopPreview:async()=>late.dispose()});
 late.update(camera,{});await flush();
 const unattended=toggle(third,"Keep monitoring after leaving Scan or closing this page");
 unattended.checked=true;unattended.onchange();
 await text(third,"Arm Grinch mode").onclick();assert(!state.armed);
 assert.equal(requests.filter(r=>r.url.endsWith("/arm")).length,1);
 console.log("Grinch mode mocked panel workflow passed")
})().catch(err=>{console.error(err);process.exitCode=1});
