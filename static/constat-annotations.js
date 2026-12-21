/* ESI CONSTATS — annotation layer. Coordinates are normalized to the whole photo. */
(() => {
  'use strict';
  const $ = id => document.getElementById(id);
  const dlg = $('annotationEditor'), canvas = $('aeCanvas'), stage = $('aeStage');
  if (!dlg || !canvas) return;
  const ctx = canvas.getContext('2d');
  const widths = {fine:.0035, normal:.006, large:.010};
  const names = {arrow:'Flèche', ellipse:'Cercle', rect:'Rectangle', pen:'Dessin', text:'Texte'};
  const clone = x => JSON.parse(JSON.stringify(x));
  const clamp = x => Math.min(1,Math.max(0,x));
  let card, source, revision, shapes=[], initial='[]', undo=[], redo=[], selected=-1;
  let tool='arrow', color='#e11d48', width='normal', zoom=1, ready=false, saving=false, drag=null, draft=null;
  let openSequence=0;
  const dirty = () => JSON.stringify(shapes)!==initial;
  const status = (s,error=false) => { $('aeStatus').textContent=s; $('aeStatus').style.color=error?'#b91c1c':''; };
  const path = () => dlg.dataset.root+'/photo/'+card.dataset.id;
  const paint = (s) => {
    const w=canvas.width, h=canvas.height, unit=Math.min(w,h);
    const pts=s.points.map(([x,y])=>[x*w,y*h]);
    const sw=Math.max(1, Math.round(unit*widths[s.width]));
    ctx.save();ctx.strokeStyle=s.color;ctx.fillStyle=s.color;ctx.lineWidth=sw;ctx.lineJoin='round';ctx.lineCap='round';
    const [a,b]=pts;
    if(s.type==='text'){
      let size=Math.max(9,Math.round(unit*.04));
      ctx.font=size+'px Arial, sans-serif';ctx.textBaseline='top';
      if(ctx.measureText(s.text).width>w-4){size=Math.max(3,Math.floor(size*(w-4)/ctx.measureText(s.text).width));ctx.font=size+'px Arial, sans-serif';}
      const textW=ctx.measureText(s.text).width;
      const x=Math.max(0,Math.min(a[0],w-textW-2)),y=Math.max(0,Math.min(a[1],h-size-2));
      ctx.strokeStyle=['#ffffff','#facc15'].includes(s.color)?'#111827':'#ffffff';
      ctx.lineWidth=Math.max(1,Math.round(unit*.0015))*2;
      ctx.strokeText(s.text,x,y,w-2);ctx.fillText(s.text,x,y,w-2);
    }else if(s.type==='pen'){
      ctx.beginPath();ctx.moveTo(...a);pts.slice(1).forEach(p=>ctx.lineTo(...p));ctx.stroke();
    }else if(s.type==='arrow'){
      const dx=b[0]-a[0],dy=b[1]-a[1],len=Math.hypot(dx,dy);
      if(len>0){
        const ux=dx/len,uy=dy/len,head=Math.min(len*.45,Math.max(sw*4,unit*.025));
        ctx.beginPath();ctx.moveTo(...a);ctx.lineTo(...b);ctx.moveTo(b[0]-ux*head-uy*head*.55,b[1]-uy*head+ux*head*.55);ctx.lineTo(...b);ctx.lineTo(b[0]-ux*head+uy*head*.55,b[1]-uy*head-ux*head*.55);ctx.stroke();
      }
    }else{
      const x=Math.min(a[0],b[0]),y=Math.min(a[1],b[1]),ww=Math.abs(b[0]-a[0]),hh=Math.abs(b[1]-a[1]);
      ctx.beginPath();
      if(s.type==='ellipse')ctx.ellipse(x+ww/2,y+hh/2,Math.max(.5,(ww-sw)/2),Math.max(.5,(hh-sw)/2),0,0,Math.PI*2);
      else ctx.rect(x+sw/2,y+sw/2,Math.max(0,ww-sw),Math.max(0,hh-sw));
      ctx.stroke();
    }
    ctx.restore();
  };
  function bounds(s){
    const xs=s.points.map(p=>p[0]),ys=s.points.map(p=>p[1]);
    let x=Math.min(...xs),y=Math.min(...ys),r=Math.max(...xs),b=Math.max(...ys);
    if(s.type==='text'){
      const unit=Math.min(canvas.width,canvas.height);let size=Math.max(9,Math.round(unit*.04));
      ctx.save();ctx.font=size+'px Arial, sans-serif';
      if(ctx.measureText(s.text).width>canvas.width-4){size=Math.max(3,Math.floor(size*(canvas.width-4)/ctx.measureText(s.text).width));ctx.font=size+'px Arial, sans-serif';}
      const tw=Math.min(1,ctx.measureText(s.text).width/canvas.width),th=size/canvas.height;ctx.restore();
      x=Math.max(0,Math.min(x,1-tw));y=Math.max(0,Math.min(y,1-th));r=x+tw;b=y+th;
    }
    return [x,y,r,b];
  }
  function draw(){
    if(!source || !ready)return;
    ctx.clearRect(0,0,canvas.width,canvas.height);ctx.drawImage(source,0,0,canvas.width,canvas.height);
    shapes.forEach(paint);if(draft)paint(draft);
    if(selected>=0 && shapes[selected] && tool==='select'){
      const [x,y,r,b]=bounds(shapes[selected]),w=canvas.width,h=canvas.height;
      ctx.save();ctx.strokeStyle='#fff';ctx.lineWidth=3;ctx.strokeRect(x*w-5,y*h-5,(r-x)*w+10,(b-y)*h+10);ctx.strokeStyle='#0284c7';ctx.setLineDash([6,4]);ctx.lineWidth=2;ctx.strokeRect(x*w-5,y*h-5,(r-x)*w+10,(b-y)*h+10);ctx.restore();
    }
  }
  function fit(){
    if(!ready)return;
    const rect=stage.getBoundingClientRect();
    const availableW=Math.max(100,rect.width-24),availableH=Math.max(120,window.innerHeight*(window.innerWidth<=720?.40:.51)-22);
    const ratio=Math.min(availableW/canvas.width,availableH/canvas.height,1)*zoom;
    canvas.style.width=Math.round(canvas.width*ratio)+'px';canvas.style.height=Math.round(canvas.height*ratio)+'px';
    $('aeZoomLabel').textContent=Math.round(zoom*100)+' %';
  }
  function tools(){
    dlg.querySelectorAll('[data-tool]').forEach(b=>{b.classList.toggle('active',b.dataset.tool===tool);b.setAttribute('aria-pressed',String(b.dataset.tool===tool));b.disabled=!ready||saving});
    dlg.querySelectorAll('[data-color]').forEach(b=>{b.classList.toggle('active',b.dataset.color===color);b.setAttribute('aria-pressed',String(b.dataset.color===color));b.disabled=!ready||saving});
    $('aeWidth').value=width;
    $('aeTextRow').hidden=!(tool==='text'||tool==='select'&&shapes[selected]?.type==='text');
    $('aeText').disabled=!ready||saving;
    $('aeHint').textContent=tool==='pan'?'Faites glisser la photo pour parcourir le zoom.':tool==='text'?'Saisissez le texte puis touchez la photo.':tool==='select'?'Choisissez un repère puis faites-le glisser.':'Tracez votre repère sur la photo.';
    canvas.style.cursor=tool==='pan'?'grab':tool==='select'?'move':'crosshair';
    const sel=$('aeSelection');sel.replaceChildren(new Option('Aucune sélection',''));
    shapes.forEach((s,i)=>sel.add(new Option((i+1)+' · '+names[s.type]+(s.type==='text'?' : '+s.text:''),String(i))));
    sel.value=selected<0?'':String(selected);
    for(const id of ['aeWidth','aeSelection','aeZoomIn','aeZoomOut','aeFit'])$(id).disabled=!ready||saving;
    $('aeUndo').disabled=!ready||saving||!undo.length;
    $('aeRedo').disabled=!ready||saving||!redo.length;
    $('aeDelete').disabled=!ready||saving||selected<0;
    $('aeClear').disabled=!ready||saving||!shapes.length;
    $('aeSave').disabled=!ready||saving||!dirty();
    $('aeClose').disabled=$('aeCancel').disabled=saving;
    draw();
  }
  function push(previous=clone(shapes)){undo.push(previous);if(undo.length>60)undo.shift();redo=[];}
  function change(fn){push();fn();tools();}
  function select(index){
    selected=index;
    if(index>=0){
      tool='select';color=shapes[index].color;width=shapes[index].width;
      $('aeText').value=shapes[index].text||'';
    }
    tools();
  }
  function setTool(t){tool=t;selected=-1;tools();}
  dlg.querySelectorAll('[data-tool]').forEach(b=>b.onclick=()=>setTool(b.dataset.tool));
  dlg.querySelectorAll('[data-color]').forEach(b=>b.onclick=()=>{
    color=b.dataset.color;
    if(tool==='select'&&selected>=0&&shapes[selected].color!==color)change(()=>shapes[selected].color=color);else tools();
  });
  $('aeWidth').onchange=e=>{width=e.target.value;if(tool==='select'&&selected>=0&&shapes[selected].width!==width)change(()=>shapes[selected].width=width);else tools();};
  $('aeText').onchange=e=>{
    if(tool==='select'&&selected>=0&&shapes[selected].type==='text'){
      const val=e.target.value.trim();if(!val){e.target.value=shapes[selected].text;return;}
      if(val!==shapes[selected].text)change(()=>shapes[selected].text=val);
    }
  };
  $('aeSelection').onchange=e=>select(e.target.value===''?-1:Number(e.target.value));
  $('aeUndo').onclick=()=>{redo.push(clone(shapes));shapes=undo.pop();selected=-1;tools();};
  $('aeRedo').onclick=()=>{undo.push(clone(shapes));shapes=redo.pop();selected=-1;tools();};
  $('aeDelete').onclick=()=>change(()=>{shapes.splice(selected,1);selected=-1});
  $('aeClear').onclick=()=>{if(confirm('Supprimer tous les repères de cette photo ?'))change(()=>{shapes=[];selected=-1})};
  $('aeZoomIn').onclick=()=>{zoom=Math.min(4,zoom*1.35);fit()};
  $('aeZoomOut').onclick=()=>{zoom=Math.max(1,zoom/1.35);fit()};
  $('aeFit').onclick=()=>{zoom=1;fit();stage.scrollTo(0,0)};
  window.addEventListener('resize',()=>{if(dlg.open)fit()});
  const xy=e=>{const r=canvas.getBoundingClientRect();return[clamp((e.clientX-r.left)/r.width),clamp((e.clientY-r.top)/r.height)]};
  function hit(p){
    const tolX=15/canvas.getBoundingClientRect().width,tolY=15/canvas.getBoundingClientRect().height;
    if(selected>=0){const [x,y,r,b]=bounds(shapes[selected]);if(p[0]>=x-tolX&&p[0]<=r+tolX&&p[1]>=y-tolY&&p[1]<=b+tolY)return selected;}
    for(let i=shapes.length-1;i>=0;i--){const [x,y,r,b]=bounds(shapes[i]);if(p[0]>=x-tolX&&p[0]<=r+tolX&&p[1]>=y-tolY&&p[1]<=b+tolY)return i;}return -1;
  }
  canvas.addEventListener('pointerdown',e=>{
    if(!ready||saving||drag||e.button!==0)return;e.preventDefault();
    const p=xy(e);
    if(tool==='pan'){drag={id:e.pointerId,pan:true,x:e.clientX,y:e.clientY,left:stage.scrollLeft,top:stage.scrollTop};canvas.setPointerCapture(e.pointerId);return;}
    if(tool==='select'){
      const i=hit(p);select(i);if(i<0)return;
      drag={id:e.pointerId,start:p,old:clone(shapes),index:i};canvas.setPointerCapture(e.pointerId);return;
    }
    if(shapes.length>=100){status('100 annotations maximum par photo.',true);return;}
    if(tool==='text'){
      const text=$('aeText').value.trim();if(!text){status('Saisissez d’abord le texte ou le numéro du repère.',true);$('aeText').focus();return;}
      change(()=>shapes.push({type:'text',color,width,points:[p],text}));status('Repère ajouté.');return;
    }
    drag={id:e.pointerId,start:p};draft={type:tool,color,width,points:[p,p]};canvas.setPointerCapture(e.pointerId);draw();
  });
  canvas.addEventListener('pointermove',e=>{
    if(!drag||drag.id!==e.pointerId)return;e.preventDefault();const p=xy(e);
    if(drag.pan){stage.scrollLeft=drag.left+drag.x-e.clientX;stage.scrollTop=drag.top+drag.y-e.clientY;return;}
    if(drag.index!==undefined){
      const old=drag.old[drag.index],pts=old.points;
      const [x,y,r,b]=bounds(old);
      const dx=Math.max(-x,Math.min(1-r,p[0]-drag.start[0])),dy=Math.max(-y,Math.min(1-b,p[1]-drag.start[1]));
      shapes[drag.index]={...old,points:pts.map(([a,b])=>[clamp(a+dx),clamp(b+dy)])};
    }else if(draft.type==='pen'){
      const prev=draft.points.at(-1);
      if(Math.hypot((p[0]-prev[0])*canvas.width,(p[1]-prev[1])*canvas.height)>2){if(draft.points.length<1000)draft.points.push(p);else draft.points[draft.points.length-1]=p;}
    }else draft.points[1]=p;
    draw();
  });
  function end(e,cancel=false){
    if(!drag||drag.id!==e.pointerId)return;
    if(cancel){if(drag.old)shapes=drag.old;}
    else if(drag.index!==undefined){if(JSON.stringify(shapes)!==JSON.stringify(drag.old))push(drag.old);}
    else if(draft){
      const p=xy(e);if(draft.type==='pen'){if(draft.points.length<1000)draft.points.push(p);else draft.points[draft.points.length-1]=p;}else draft.points[1]=p;
      const [a,b]=[draft.points[0],draft.points.at(-1)];
      if(draft.type==='pen'||Math.hypot((a[0]-b[0])*canvas.width,(a[1]-b[1])*canvas.height)>3){push();shapes.push(draft);}
    }
    drag=null;draft=null;tools();
  }
  canvas.addEventListener('pointerup',e=>end(e));canvas.addEventListener('pointercancel',e=>end(e,true));
  canvas.addEventListener('lostpointercapture',e=>end(e,true));
  async function json(res){const j=await res.json().catch(()=>({}));if(!res.ok)throw Error(j.error||'Erreur '+res.status);return j;}
  function loadImage(url){return new Promise((resolve,reject)=>{const im=new Image();im.onload=()=>resolve(im);im.onerror=()=>reject(Error('Impossible de charger la photographie.'));im.src=url;});}
  async function open(c){
    if(dlg.open||c.dataset.cat!=='Anomalies')return;
    card=c;const seq=++openSequence;source=null;ready=false;saving=false;shapes=[];undo=[];redo=[];initial='[]';selected=-1;tool='arrow';color='#e11d48';width='normal';drag=draft=null;zoom=1;$('aeText').value='';canvas.hidden=true;
    dlg.showModal();tools();status('Chargement de la photo…');
    try{
      const [data,im]=await Promise.all([fetch(path()+'/annotations',{cache:'no-store'}).then(json),loadImage(path()+'/editor')]);
      if(seq!==openSequence||!dlg.open)return;
      shapes=data.annotations;revision=data.revision;initial=JSON.stringify(shapes);source=im;canvas.width=im.naturalWidth;canvas.height=im.naturalHeight;ready=true;canvas.hidden=false;
      fit();tools();status(dlg.dataset.finished==='1'?'Constat validé : les repères modifiés apparaîtront dans les prochains exports.':'Les repères seront visibles dans le PDF.');
    }catch(e){if(seq===openSequence&&dlg.open)status(e.message,true);}
  }
  $('gallery').addEventListener('click',e=>{const b=e.target.closest('.annotate');if(b)open(b.closest('.photo-entry'))});
  function close(){
    if(saving)return;
    if(dirty()&&!confirm('Fermer sans enregistrer les modifications ?'))return;
    ++openSequence;ready=false;dlg.close();
  }
  $('aeClose').onclick=$('aeCancel').onclick=close;
  dlg.addEventListener('cancel',e=>{e.preventDefault();close()});
  $('aeSave').onclick=async()=>{
    if(!ready||saving||!dirty())return;
    if(dlg.dataset.finished==='1'&&!confirm('Modifier les annotations de ce constat validé ? Les prochains PDF seront actualisés.'))return;
    saving=true;tools();status('Enregistrement…');
    try{
      const result=await fetch(path()+'/annotations',{method:'POST',headers:{'Content-Type':'application/json','X-Constats-CSRF':dlg.dataset.token},body:JSON.stringify({annotations:shapes,revision})}).then(json);
      const annotated=result.annotated;card.dataset.annotated=annotated?'1':'0';
      const view=card.querySelector('.photo-view');view.href=path()+'/'+(annotated?'annotated':'original');
      view.querySelector('img').src=path()+'/thumb?v='+encodeURIComponent(result.revision);
      view.querySelector('small').textContent='Anomalies'+(annotated?' · Annotée':'');
      card.querySelector('.annotate').textContent='✎ '+(annotated?'Modifier les annotations':'Annoter');
      card.querySelector('.original-link').hidden=!annotated;
      revision=result.revision;initial=JSON.stringify(shapes);saving=false;ready=false;dlg.close();
    }catch(e){saving=false;tools();status(e.message,true);}
  };
  window.addEventListener('beforeunload',e=>{if(dlg.open&&(dirty()||saving)){e.preventDefault();e.returnValue='';}});
})();
