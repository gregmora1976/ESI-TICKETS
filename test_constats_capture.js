const vm=require('node:vm'), fs=require('node:fs'), assert=require('node:assert/strict');
class Node {
 constructor(tag='div',id=''){this.tag=tag;this.id=id;this.children=[];this.dataset={};this.handlers={};this.hidden=false;this.disabled=false;this.value='';this.checked=false;this.textContent='';this.className='';this.parent=null;this.classList={contains:c=>this.className.split(' ').includes(c),toggle:(c,on)=>{let ws=this.className.split(' ').filter(x=>x&&x!==c);if(on)ws.push(c);this.className=ws.join(' ')},remove:c=>this.classList.toggle(c,false)}}
 append(...nodes){for(const node of nodes){node.parent=this;this.children.push(node)}}
 remove(){if(this.parent)this.parent.children=this.parent.children.filter(x=>x!==this)}
 removeAttribute(n){delete this[n]}
 addEventListener(name,fn){this.handlers[name]=fn}
 fire(name,event={}){return this.handlers[name]?.({target:this,preventDefault(){},...event})}
 match(s){if(s.startsWith('.'))return this.classList.contains(s.slice(1));if(s==='[data-cat]')return this.dataset.cat!==undefined;return s===this.tag}
 querySelectorAll(s){let all=[];let spl=s.split(' ');for(const n of this.children){if(n.match(spl.at(-1))&&(spl.length===1||n.parent?.match(spl[0])))all.push(n);all.push(...n.querySelectorAll(s))}return all}
 querySelector(s){return this.querySelectorAll(s)[0]||null}
 closest(s){return this.match(s)?this:this.parent?.closest(s)}
 scrollIntoView(){}
}
const ids={};const names=['constatConfig','gallery','filter','pdf','count','pendingCount','classifyPanel','selectionCount','selectAll','clearSelection','classifyCategories','cameraQueue','galleryQueue','retryUploads','retryGallery','finishHint','finishBtn','camera','native','import','stop','snap','preview','video','retake','acceptPhoto','msg','classificationMsg','cameraPanel','sessionCount','photosSection','capture','file','finish'];
for(const name of names)ids[name]=new Node('div',name);
ids.constatConfig.dataset={root:'/constats/test',token:'test',pending:'À classer',editable:'1'};
const cat=['État général','Anomalies','Emballage'].map(c=>{let b=new Node('button');b.dataset.cat=c;b.textContent=c;ids.classifyCategories.append(b);return b});
let stopped=false;const stream={getTracks:()=>[{stop(){stopped=true}}]};
ids.video.videoWidth=640;ids.video.videoHeight=480;ids.video.readyState=4;ids.video.play=async()=>{};
let uploads=0, failed=false;let scheduled=[];
class FormData{constructor(){this.entries={}}append(k,v){this.entries[k]=v}}
const ctx={document:{getElementById:id=>ids[id],createTextNode:t=>new Node('text'),createElement(tag){if(tag==='canvas')return{width:0,height:0,getContext:()=>({drawImage(){}}),toBlob:cb=>cb({})};return new Node(tag)}},
 window:{addEventListener(){}},navigator:{mediaDevices:{getUserMedia:async()=>stream}},URL:{createObjectURL:()=>'blob:fake',revokeObjectURL(){}},
 FormData,confirm:()=>true,crypto:{randomUUID:()=>String(uploads+scheduled.length+1)},
 fetch:async(url,opts)=>{if(url.endsWith('/photo')){uploads++;assert.equal(opts.body.entries.category,'À classer');const id=String(uploads);return await new Promise(resolve=>scheduled.push(()=>resolve({ok:!failed,status:500,json:async()=>failed?{error:'test error'}:{ok:true,id,category:'À classer'}})))}let d=JSON.parse(opts.body);return{ok:true,json:async()=>({ok:true,categories:Object.fromEntries(d.ids.map(id=>[id,d.category]))})}},
 console};
vm.createContext(ctx);
vm.runInContext(fs.readFileSync(require('node:path').join(__dirname,'static/constat-capture.js'),'utf8'),ctx);
const flush=()=>new Promise(r=>setImmediate(r));
(async()=>{
 assert(ids.finishBtn.disabled);
 await ids.camera.fire('click'); assert(ids.video.srcObject===stream);
 ids.snap.fire('click');ids.retake.fire('click');assert.equal(uploads,0);
 ids.snap.fire('click');ids.acceptPhoto.fire('click');
 ids.snap.fire('click');ids.acceptPhoto.fire('click');
 assert.equal(ids.sessionCount.textContent,'2 photos validées');
 assert.equal(uploads,1); assert.equal(stopped,false);
 ids.stop.fire('click');assert(stopped);assert(ids.finishBtn.disabled);
 scheduled.shift()();await flush();assert.equal(uploads,2);
 scheduled.shift()();await flush();
 assert.equal(ids.gallery.children.length,2);
 assert.equal(ids.pendingCount.textContent,'2');
 ids.selectAll.fire('click');assert.equal(ids.selectionCount.textContent,'2 sélectionnées');
 await ids.classifyCategories.fire('click',{target:cat[1]});await flush();
 assert.equal(ids.gallery.querySelectorAll('.annotate').length,2);
 assert.equal(ids.pendingCount.textContent,'0');assert(!ids.finishBtn.disabled);
 ids.file.fire('change',{target:{files:[{}],value:''}});failed=true;
 scheduled.shift()();await flush();assert(ids.finishBtn.disabled);assert(!ids.retryUploads.hidden);
 failed=false;ids.retryUploads.fire('click');scheduled.shift()();await flush();
 ids.selectAll.fire('click');await ids.classifyCategories.fire('click',{target:cat[2]});await flush();
 assert(!ids.finishBtn.disabled);
 assert.equal(ids.gallery.querySelectorAll('.annotate').length,2);
 console.log('OK UI logic: capture/reprise, queue non bloquante, arrêt caméra, sélection multiple, classement, annotations, retry, validation');
})().catch(err=>{console.error(err);process.exit(1)});
