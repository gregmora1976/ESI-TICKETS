/* Local ZIP indexing: nothing is extracted to disk; each PDF is sent separately.
   Standard, single-volume ZIP (stored or deflate). ZIP64/encrypted archives rejected. */
(() => {
  'use strict';
  const MAX_PDF=80*1024*1024;
  const {readZip}=window.ESIHistoricalZip;
  const $=id=>document.getElementById(id);
  const el=$('historical'); if(!el)return;
  const form=$('historic-form'), fields=form.elements, list=$('historic-list'), review=$('historic-review');
  const next=$('historic-next'),stop=$('historic-stop'),commit=$('historic-commit'),skip=$('historic-skip'),picker=$('historic-files');
  const progress=$('historic-progress'),msg=$('historic-message'),target=fields.target_esi,proposal=$('historic-candidates');
  const categories=['État général','Anomalies','Emballage','Avant intervention','Après intervention','Autre'];
  let queue=[],current=null,analysis=null,busy=false,halt=false,loadGeneration=0;
  const status=(s)=>{msg.textContent=s;};
  const text=(tag,s)=>{let x=document.createElement(tag);x.textContent=s;return x;};
  const option=(select,value,label)=>{const x=new Option(label,value);select.add(x);return x;};
  function render(){
    list.replaceChildren();
    for(const f of queue){
      let row=text('div','');row.className='hist-file';row.dataset.state=f.state;
      row.append(text('strong',f.name),text('small',f.message||'En attente'));
      if(f.url){let a=text('a','Ouvrir le constat');a.href=f.url;row.append(a);}
      list.append(row);
    }
    const done=queue.filter(x=>['ok','duplicate','skipped','error'].includes(x.state)).length;
    progress.textContent=queue.length?done+' / '+queue.length+' document(s) traités':'';
    next.disabled=busy||!!analysis||!queue.some(x=>x.state==='waiting');
    stop.disabled=!busy;
    picker.disabled=busy||!!analysis;
    commit.disabled=busy||!analysis;
    skip.disabled=busy||!analysis;
  }
  async function api(path,body){
    const headers={'X-Constats-CSRF':el.dataset.csrf};
    if(!(body instanceof FormData)){headers['Content-Type']='application/json';body=JSON.stringify(body);}
    const res=await fetch(el.dataset.root+path,{method:'POST',headers,body,credentials:'same-origin'});
    let payload={};try{payload=await res.json();}catch(e){}
    if(!res.ok){const e=Error(payload.error||'Erreur serveur ('+res.status+'). Réessayez ou poursuivez le lot.');e.payload=payload;throw e;}
    return payload;
  }
  function setTarget(value,label){target.replaceChildren();option(target,value,label);target.value=value;}
  function applyCandidate(c){fields.client.value=c.client;fields.dossier.value=c.dossier;setTarget(c.esi_id,[c.esi_id,c.reference,c.description].filter(Boolean).join(' · '));$('historic-target-status').textContent='Correspondance proposée — vérifier avant validation.';}
  function show(a){
    analysis=a;review.hidden=false;$('historic-name').textContent=current.name;
    $('historic-info').textContent=a.pages+' page(s) · '+a.images.length+' photographie(s) extraite(s)'+(a.metadata.inventaire?' · Inventaire : '+a.metadata.inventaire:'')+(!a.text_detected?' · Aucun texte détecté, renseignez manuellement les champs.':'')+(a.metadata.observations_truncated?' · Observations tronquées à 5 000 caractères : vérifier.':'')+(a.existing?' · Import incomplet à reprendre.':'');
    const m=a.existing||a.metadata;for(const k of ['client','dossier','titre','date','lieu','operateur','observations'])fields[k].value=m[k]||'';
    if(!fields.client.value&&el.dataset.scope)fields.client.value=el.dataset.scope;
    proposal.replaceChildren();option(proposal,'','Choisir une correspondance ou rechercher dans le dossier');
    a.candidates.forEach((c,i)=>option(proposal,String(i),[c.esi_id,c.reference,c.description,c.client,c.dossier].filter(Boolean).join(' · ')));
    target.replaceChildren();option(target,'','Choisir un élément');
    $('historic-target-status').textContent='';
    if(a.existing)setTarget(a.existing.target_esi,a.existing.target_esi+' — rattachement déjà validé');
    else if(a.candidates.length===1){proposal.value='0';applyCandidate(a.candidates[0]);}
    $('historic-candidates-wrap').hidden=!!a.existing;
    for(const k of ['client','dossier','titre','date','lieu','operateur','observations','target_esi'])fields[k].disabled=!!a.existing;
    $('historic-load').disabled=!!a.existing;
    commit.textContent=a.existing?'Reprendre l’import':'Valider et importer';
    $('historic-photos').open=false;$('historic-gallery').replaceChildren();render();
  }
  $('historic-photos').addEventListener('toggle',()=>{
    const gal=$('historic-gallery');if(!$('historic-photos').open||!analysis||gal.childNodes.length)return;
    for(const [i,p] of analysis.images.entries()){
      const fig=document.createElement('figure'),im=document.createElement('img');im.src='data:image/jpeg;base64,'+p.data;im.loading='lazy';im.alt='Photographie '+(i+1);
      const select=document.createElement('select');select.setAttribute('aria-label','Catégorie photo '+(i+1));categories.forEach(c=>option(select,c,c));select.value=p.categorie;select.disabled=!!analysis.existing;select.addEventListener('change',()=>p.categorie=select.value);
      fig.append(im,text('figcaption','Photo '+(i+1)+' · page '+p.page),select);gal.append(fig);
    }
  });
  async function analyze(){
    if(busy||analysis)return;current=queue.find(f=>f.state==='waiting');if(!current)return;
    busy=true;halt=false;current.state='working';current.message='Analyse en cours…';status(current.name);render();
    try{
      const data=new FormData();data.append('pdf',await current.get());
      const a=await api('/analyser',data);
      if(a.duplicate){current.state='duplicate';current.message=a.trashed?'Déjà dans la corbeille — restauration administrateur nécessaire.':'Déjà importé, ignoré.';status(current.message);}
      else{current.state='review';current.message='À vérifier';show(a);status('Vérifiez les données proposées et validez.');}
    }catch(e){current.state='error';current.message=e.message;status(e.message);}
    finally{busy=false;render();}
  }
  picker.addEventListener('change',async()=>{
    if(busy||analysis)return;busy=true;halt=false;queue=[];review.hidden=true;render();status('Lecture des fichiers…');
    try{
      for(const f of picker.files){
        if(/\.pdf$/i.test(f.name)){queue.push(f.size<=MAX_PDF?{name:f.name,state:'waiting',get:async()=>f}:{name:f.name,state:'error',message:'PDF trop volumineux.'});}
        else if(/\.zip$/i.test(f.name)){try{const items=await readZip(f);queue.push(...items);if(!items.length)queue.push({name:f.name,state:'error',message:'Aucun PDF dans ce ZIP.'});}catch(e){queue.push({name:f.name,state:'error',message:e.message});}}
      }
    }finally{busy=false;picker.value='';render();}
    if(queue.some(x=>x.state==='waiting'))await analyze();else status('Aucun PDF exploitable.');
  });
  proposal.addEventListener('change',()=>{if(proposal.value!==''&&analysis){++loadGeneration;applyCandidate(analysis.candidates[Number(proposal.value)]);}});
  for(const field of [fields.client,fields.dossier])field.addEventListener('input',()=>{
    ++loadGeneration;proposal.value='';target.replaceChildren();option(target,'','Charger les éléments');$('historic-target-status').textContent='Chargez les éléments correspondant au nouveau client/dossier.';
  });
  $('historic-load').addEventListener('click',async()=>{
    if(!fields.client.value.trim()||!fields.dossier.value.trim()){status('Renseignez le client et le dossier.');return;}
    const gen=++loadGeneration;const params=new URLSearchParams({client:fields.client.value,dossier:fields.dossier.value});
    $('historic-target-status').textContent='Chargement…';
    try{const res=await fetch(el.dataset.objects+'?'+params);if(!res.ok)throw Error();const rows=await res.json();if(gen!==loadGeneration)return;
      target.replaceChildren();option(target,'','Choisir un élément');for(const r of rows)option(target,r.esi_id,[r.esi_id,r.reference,r.description,r.kind].filter(Boolean).join(' · '));
      $('historic-target-status').textContent=rows.length+' élément(s) trouvé(s).';
    }catch(e){if(gen===loadGeneration)$('historic-target-status').textContent='Recherche indisponible. Réessayez.';}
  });
  function closeReview(){analysis=null;review.hidden=true;$('historic-gallery').replaceChildren();render();}
  next.onclick=analyze;stop.onclick=()=>{halt=true;status('Arrêt demandé. Le travail déjà enregistré sera conservé.');};
  skip.onclick=()=>{current.state='skipped';current.message='Passé sans publication';closeReview();status('Document passé.');};
  form.addEventListener('submit',async e=>{
    e.preventDefault();if(busy||!analysis)return;
    let a=analysis,job=null;busy=true;halt=false;render();current.state='working';
    try{
      const data=Object.fromEntries(new FormData(form));data.token=a.token;data.categories=a.images.map(p=>p.categorie);
      try{job=await api('/initialiser',data);}catch(e){
        if(!e.payload?.possible_duplicate)throw e;
        const desc=e.payload.matches.map(x=>x.titre+(x.trashed?' (corbeille)':'')).join('\n');
        if(!window.confirm(e.message+'\n\n'+desc+'\n\nImporter malgré cette correspondance ?')){current.state='review';current.message='Doublon possible — à vérifier';status('Import non lancé. Corrigez la sélection ou passez ce document.');return;}
        job=await api('/initialiser',{...data,confirm_duplicate:true});
      }
      const done=new Set(job.uploaded||[]);
      for(let i=0;i<a.images.length;i++){
        if(halt)throw Error('Import arrêté. Resélectionnez ce PDF pour reprendre les photos manquantes.');
        if(done.has(i))continue;
        current.message='Photo '+(i+1)+' / '+a.images.length;status(current.message);render();
        const b=atob(a.images[i].data),u=new Uint8Array(b.length);for(let j=0;j<b.length;j++)u[j]=b.charCodeAt(j);
        const fd=new FormData();fd.append('photo',new Blob([u],{type:'image/jpeg'}),'photo.jpg');
        await api('/'+job.id+'/photo/'+i,fd);done.add(i);
      }
      if(halt)throw Error('Import arrêté avant publication. Réanalysez ce PDF pour reprendre.');
      const result=await api('/'+job.id+'/terminer',{});current.state='ok';current.message='Import terminé';current.url=result.url;closeReview();status('Constat importé.');
    }catch(e){current.state=job?'error':'review';current.message=e.message;status(e.message);if(job)closeReview();}
    finally{busy=false;render();}
  });
  render();
})();
