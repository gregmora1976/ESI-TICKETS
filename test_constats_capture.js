/* Regression of the real UI script using a simulated DOM, camera and HTTP API. */
const vm=require('node:vm'),fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict');

class Node {
  constructor(tag='div',id=''){
    this.tag=tag;this.tagName=tag.toUpperCase();this.id=id;this.children=[];this.dataset={};this.handlers={};this.hidden=false;this.disabled=false;this.value='';this.checked=false;this._text='';this.className='';this.parentElement=null;
    this.classList={contains:c=>this.className.split(' ').includes(c),toggle:(c,on)=>{let ws=this.className.split(' ').filter(x=>x&&x!==c);let v=on===undefined?!this.classList.contains(c):on;if(v)ws.push(c);this.className=ws.join(' ');return v;},remove:c=>this.classList.toggle(c,false),add:c=>this.classList.toggle(c,true)};
  }
  get textContent(){return this._text+this.children.map(c=>c.textContent).join('')}
  set textContent(t){this._text=String(t);this.children=[]}
  get options(){return this.children}
  append(...nodes){for(const node of nodes){node.remove();node.parentElement=this;this.children.push(node)}}
  insertBefore(node,ref){node.remove();node.parentElement=this;const at=this.children.indexOf(ref);if(at<0)this.children.push(node);else this.children.splice(at,0,node)}
  remove(){if(this.parentElement)this.parentElement.children=this.parentElement.children.filter(x=>x!==this);this.parentElement=null}
  setAttribute(n,v){this[n]=String(v)}
  removeAttribute(n){delete this[n]}
  addEventListener(name,fn){(this.handlers[name]||=[]).push(fn)}
  fire(name,event={}){return Promise.all((this.handlers[name]||[]).map(fn=>fn({target:this,preventDefault(){},...event})))}
  click(){return this.fire('click')}
  match(s){
    if(s.endsWith(':not([hidden])'))return !this.hidden&&this.match(s.slice(0,-14));
    if(s.startsWith('.'))return this.classList.contains(s.slice(1));
    if(s.startsWith('[data-'))return this.dataset[s.slice(6,-1).replace(/-([a-z])/g,(_,x)=>x.toUpperCase())]!==undefined;
    return s===this.tag;
  }
  querySelectorAll(s){let all=[];for(const n of this.children){if(n.match(s))all.push(n);all.push(...n.querySelectorAll(s))}return all}
  querySelector(s){return this.querySelectorAll(s)[0]||null}
  closest(s){return this.match(s)?this:this.parentElement?.closest(s)}
  scrollIntoView(){} scrollTo(){}
  showModal(){this.open=true} close(){this.open=false;this.fire('close')}
}
const categories=['À classer','État général','Emballage','Anomalies','Avant intervention','Après intervention','Autre'];
const pending=categories[0],root='/constats/test',removedPrefix='Écartée : ';
const script=fs.readFileSync(path.join(__dirname,'static/constat-capture.js'),'utf8');
const flush=()=>new Promise(resolve=>setImmediate(resolve));

function setup(editable=true){
  const ids={},body=new Node('body');
  const names=['constatConfig','gallery','filter','filterTabs','pdf','pdfCategory','count','emptyGallery','pendingCount','pendingBadge','classifyPanel','selectionCount','selectionFeedback','selectAll','clearSelection','classifyCategories','cameraQueue','galleryQueue','retryUploads','retryGallery','finishHint','finishBtn','camera','native','import','stop','snap','preview','video','retake','acceptPhoto','msg','cameraMsg','classificationMsg','cameraPanel','sessionCount','photosSection','capture','file','finish','finishPanel','finishSummary','closeFinish','normalDock','selectionDock','dockTitle','dockAction','stepCapture','stepClassify','stepFinish','discardSelected','discardedList','discardedCount','discardedPanel','otherTypes','photoViewer','viewerStage','viewerImage','viewerCaption','viewerClose','viewerPrev','viewerNext','viewerZoom','viewerVariant'];
  for(const name of names){ids[name]=new Node('div',name);body.append(ids[name]);}
  ids.constatConfig.dataset={root,token:'test',pending,editable:editable?'1':'0',discarded:removedPrefix};
  ids.emptyGallery.append(new Node('p'));
  for(const c of ['',...categories]){
    const option=new Node('option');option.value=c;ids.filter.append(option);
    const button=new Node('button');button.dataset.filter=c;const count=new Node('span');count.dataset.count='';button.append(count);ids.filterTabs.append(button);
  }
  const categoryButtons={};for(const c of categories){let b=new Node('button');b.dataset.cat=c;b.textContent=c;ids.classifyCategories.append(b);categoryButtons[c]=b;}
  let stopped=false;const stream={getTracks:()=>[{stop(){stopped=true}}]};
  ids.video.videoWidth=640;ids.video.videoHeight=480;ids.video.readyState=4;ids.video.play=async()=>{};
  let uploads=0,failNext=false,scheduled=[],responseRows={};
  class FormData{constructor(){this.entries={}}append(k,v){this.entries[k]=v}}
  const ctx={document:{body,getElementById:id=>ids[id],querySelectorAll:s=>body.querySelectorAll(s),createElement(tag){if(tag==='canvas')return{width:0,height:0,getContext:()=>({drawImage(){}}),toBlob:cb=>cb({})};return new Node(tag)}},
    window:{addEventListener(){}},navigator:{mediaDevices:{getUserMedia:async()=>stream}},URL:{createObjectURL:()=>'blob:fake',revokeObjectURL(){}},
    FormData,confirm:()=>true,crypto:{randomUUID:()=>String(uploads+scheduled.length+1)},
    fetch:async(url,opts)=>{
      if(url.endsWith('/photo')){
        uploads++;assert.equal(opts.body.entries.category,pending);const id=String(uploads);
        return new Promise(resolve=>scheduled.push(()=>{const failed=failNext;failNext=false;if(!failed)responseRows[id]=pending;resolve({ok:!failed,status:500,json:async()=>failed?{error:'test error'}:{ok:true,id,category:pending}});}));
      }
      const d=JSON.parse(opts.body),action=url.split('/').pop(),result={};
      for(const id of d.ids){assert.equal(responseRows[id],d.expected[id]);const next=action==='discard'?removedPrefix+d.expected[id]:action==='restore'?d.expected[id].slice(removedPrefix.length):d.category;responseRows[id]=result[id]=next;}
      return {ok:true,json:async()=>({ok:true,categories:result})};
    },console};
  function initialCard(id,cat,order,annotated=false){
    const c=new Node('article');c.className='photo-entry';c.dataset={id,cat,order:String(order),annotated:annotated?'1':'0'};
    const a=new Node('a');a.className='photo-view';a.href=root+'/photo/'+id+'/'+(annotated?'annotated':'original');a.append(new Node('img'),new Node('small'));c.append(a);ids.gallery.append(c);responseRows[id]=cat;return c;
  }
  return {ids,ctx,categoryButtons,initialCard,run:()=>vm.runInContext(script,vm.createContext(ctx)),scheduled,get uploads(){return uploads},fail:()=>{failNext=true},get stopped(){return stopped}};
}

(async()=>{
  const f=setup(),{$unused,ids,categoryButtons,scheduled}=f;
  f.run();
  assert(ids.finishBtn.disabled);
  await ids.camera.fire('click');assert(ids.cameraPanel.open);assert(ids.video.srcObject);
  await ids.snap.fire('click');await ids.retake.fire('click');assert.equal(f.uploads,0);
  await ids.snap.fire('click');await ids.acceptPhoto.fire('click');
  await ids.snap.fire('click');await ids.acceptPhoto.fire('click');
  assert.equal(ids.sessionCount.textContent,'2 photos validées');
  assert.equal(f.uploads,1);assert.equal(ids.gallery.querySelectorAll('.local-photo').length,2);
  assert(!f.stopped);await ids.stop.fire('click');assert(f.stopped);assert(!ids.cameraPanel.open);
  scheduled.shift()();await flush();assert.equal(f.uploads,2);
  scheduled.shift()();await flush();
  assert.equal(ids.count.textContent,'2');assert.equal(ids.pendingCount.textContent,'2');
  await ids.selectAll.fire('click');assert.equal(ids.selectionCount.textContent,'2 photos sélectionnées');
  await ids.classifyCategories.fire('click',{target:categoryButtons['Anomalies']});await flush();
  assert.equal(ids.gallery.querySelectorAll('.annotate').length,2);assert.equal(ids.pendingCount.textContent,'0');assert(!ids.finishBtn.disabled);
  let selected=ids.gallery.querySelectorAll('.photo-entry')[0];
  await ids.gallery.fire('click',{target:selected.querySelector('.photo-view')});
  await ids.classifyCategories.fire('click',{target:categoryButtons['État général']});await flush();
  assert.equal(selected.dataset.cat,'État général');assert.equal(ids.gallery.querySelectorAll('.annotate').length,1);
  await ids.gallery.fire('click',{target:selected.querySelector('.photo-view')});await ids.discardSelected.fire('click');await flush();
  assert.equal(ids.count.textContent,'1');assert.equal(ids.discardedCount.textContent,'1');
  const archived=ids.discardedList.querySelector('.discarded-photo');await ids.discardedList.fire('click',{target:archived.querySelector('.restore-photo')});await flush();
  assert.equal(ids.count.textContent,'2');assert.equal(ids.discardedCount.textContent,'0');
  f.fail();await ids.file.fire('change',{target:{files:[{}],value:''}});scheduled.shift()();await flush();assert(ids.finishBtn.disabled);assert(!ids.retryGallery.hidden);
  await ids.retryGallery.fire('click');scheduled.shift()();await flush();
  await ids.selectAll.fire('click');await ids.classifyCategories.fire('click',{target:categoryButtons['Emballage']});await flush();
  assert(!ids.finishBtn.disabled);await ids.dockAction.fire('click');assert(ids.finishPanel.open);
  // A finished report groups and filters photos without changing the full PDF.
  const done=setup(false),d=done.ids;
  const c=done.initialCard('x','Anomalies',1,true);done.initialCard('y','Emballage',2);
  d.pdf.href=root+'/pdf';done.run();
  const anomalyTab=d.filterTabs.querySelectorAll('[data-filter]').find(b=>b.dataset.filter==='Anomalies');
  await d.filterTabs.fire('click',{target:anomalyTab});assert.equal(d.pdf.href,root+'/pdf');
  assert.equal(d.pdfCategory.href,root+'/pdf?categorie=Anomalies');
  await d.gallery.fire('click',{target:c.querySelector('.photo-view')});assert(d.photoViewer.open);assert.equal(d.viewerImage.src,root+'/photo/x/annotated');
  await d.viewerVariant.fire('click');assert.equal(d.viewerImage.src,root+'/photo/x/original');
  console.log('OK: continuous capture, upload queue, selection, reclassification, discard/restore, retry, finish, completed gallery and viewer');
})().catch(err=>{console.error(err);process.exit(1)});
