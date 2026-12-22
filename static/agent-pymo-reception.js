/* Agent PYMO : préparation et confirmation explicite d'une réception physique. */
(()=>{'use strict';
const form=document.getElementById('pymo-arrival-form');if(!form)return;
const $=id=>document.getElementById(id);
const rows=[...form.querySelectorAll('[data-row-index]')].filter(r=>Number(r.dataset.remaining)>0);
const prep=$('arrival-prepare'),submit=$('arrival-validate'),planBlock=$('arrival-plan'),count=$('arrival-package-count'),message=$('arrival-message');
let plan=null,units=[],selections=[],busy=false,duplicateSequence=0,duplicateTimer,visibleToken="";
const matchesUI=window.ESIReceptionMatches;
const types=['Softpack','Carton','Caisse bois'];
function say(t,error=false){message.textContent=t;message.classList.toggle('alert',error);}
function invalidate(){++duplicateSequence;clearTimeout(duplicateTimer);visibleToken="";plan=null;units=[];selections=[];planBlock.hidden=true;$('arrival-article-details').replaceChildren();$('arrival-pack-types').replaceChildren();$('arrival-units').replaceChildren();count.min=0;count.max=0;count.value=0;}
function readSelections(){
    return rows.map(r=>({index:Number(r.dataset.rowIndex),quantite_recue:Number(r.querySelector('[data-arrival-qty]').value),
        projet:r.querySelector('[data-arrival-project]').value.trim(),parts:Number(r.querySelector('[data-arrival-parts]').value)})).filter(r=>r.quantite_recue>0);
}
function setBusy(on){busy=on;prep.disabled=on;submit.disabled=on||!plan;$('arrival-all').disabled=on;
    form.querySelectorAll('input,textarea,select').forEach(e=>{if(!e.readOnly)e.disabled=on;});
}
rows.forEach(r=>r.addEventListener('input',()=>{invalidate();say('');}));
$('arrival-all').onclick=()=>{rows.forEach(r=>{r.querySelector('[data-arrival-qty]').value=r.dataset.remaining;});invalidate();say('');};
async function call(url,body){
    const multipart=body instanceof FormData; const headers={'X-ESI-CSRF':form.dataset.csrf};if(!multipart)headers['Content-Type']='application/json';
    const res=await fetch(url,{method:'POST',headers,body:multipart?body:JSON.stringify(body),cache:'no-store'});
    const data=await res.json().catch(()=>({}));if(!res.ok||!data.ok)throw Error(data.error||'Opération non confirmée. Actualisez avant de réessayer.');return data;
}
function makeOption(value,text){const o=document.createElement('option');o.value=value;o.textContent=text;return o;}
function free(){return units.filter(u=>!u.prepacking);}
function defaultCount(){return new Set(free().map(u=>u.dossier)).size;}
const schema=JSON.parse($('arrival-field-schema').textContent);
function groupFor(key){if(key.startsWith('oeuvre_')||key==='artiste')return 'Œuvre';if(key.startsWith('source_')||key.startsWith('preteur_'))return 'Informations source';if(key.startsWith('ima_')||key==='statut_douanier')return 'Douane';return 'Article';}
function el(tag,cls,text){const e=document.createElement(tag);if(cls)e.className=cls;if(text)e.textContent=text;return e;}
async function checkDuplicates(){
  const seq=++duplicateSequence;
  const review=await call(form.dataset.duplicates,{version:form.dataset.version,plan,items:selections,article_details:articleChanges()});
  if(seq!==duplicateSequence||!plan)return null;
  for(const editor of $('arrival-article-details').querySelectorAll('[data-unit]')){
    const found=review.matches[editor.dataset.unit]||[];
    matchesUI.render(editor.querySelector('[data-duplicate-panel]'),found,null,true);
    if(found.length)editor.open=true;
  }
  return review;
}
function scheduleDuplicates(){
  ++duplicateSequence;clearTimeout(duplicateTimer);visibleToken='';
  if(!plan)return;
  for(const editor of $('arrival-article-details').querySelectorAll('[data-unit]'))matchesUI.render(editor.querySelector('[data-duplicate-panel]'),[]);
  duplicateTimer=setTimeout(async()=>{try{const review=await checkDuplicates();if(review)visibleToken=review.token;}catch(e){if(!busy)say(e.message,true);}},650);
}
function renderEditors(){
  const target=$('arrival-article-details');target.replaceChildren();
  for(const u of units){
    const editor=el('details','article-editor');editor.dataset.unit=u.key;
    const summary=el('summary','',[u.esi_id||'N° ESI à attribuer',u.reference,u.description,u.statut_logistique,u.part_index?'Partie '+u.part_index+'/'+u.part_total:''].filter(Boolean).join(' · '));
    editor.append(summary);if(units.length===1)editor.open=true;
    const inner=el('div','article-editor-inner');editor.append(inner);
    const panel=matchesUI.panel();panel.dataset.duplicatePanel='';inner.append(panel);
    const groups=new Map();
    for(const [key,label,type] of schema){
      const name=groupFor(key);if(!groups.has(name)){
        const fieldset=el('fieldset');fieldset.append(el('legend','',name));const grid=el('div','article-editor-fields');fieldset.append(grid);inner.append(fieldset);groups.set(name,grid);
      }
      const lab=el('label',key==='description'||key==='oeuvre_titre'?'field-wide':'',label);
      const input=el('input');input.type='text';input.dataset.field=key;input.value=u.fields[key]||'';input.maxLength=key==='description'?500:250;if(type==='number')input.inputMode='decimal';lab.append(input);groups.get(name).append(lab);
    }
    const metric=el('div','article-metrics');
    function updateMetric(){
      const number=k=>{const value=editor.querySelector('[data-field="'+k+'"]').value.trim().replace(',','.');return value!==''&&Number.isFinite(Number(value))&&Number(value)>=0?Number(value):null;};
      const fmt=n=>n===null?'—':Number(n.toFixed(6)).toLocaleString('fr-FR',{maximumFractionDigits:6});
      const calc=prefix=>{const l=number(prefix+'longueur_cm'),w=number(prefix+'largeur_cm'),h=number(prefix+'hauteur_cm');return fmt(l===null||w===null||h===null?null:l*w*h/1e6)+' m³ · '+fmt(l===null||w===null?null:l*w/1e4)+' m²';};
      metric.textContent='Article : '+calc('')+' / Œuvre : '+calc('oeuvre_');
    }
    inner.append(metric);editor.addEventListener('input',e=>{updateMetric();if(['reference','oeuvre_reference','oeuvre_inventaire','artiste','oeuvre_titre','oeuvre_longueur_cm','oeuvre_largeur_cm','oeuvre_hauteur_cm','longueur_cm','largeur_cm','hauteur_cm'].includes(e.target.dataset.field))scheduleDuplicates();});updateMetric();
    const photo=el('div','article-photo');photo.append(el('strong','','Photo principale'));
    if(u.esi_id&&u.has_photo){const img=el('img');img.src='/api/articles/'+encodeURIComponent(u.esi_id)+'/photo';img.alt='Photo actuelle';img.loading='lazy';photo.append(img);}
    const label=el('label','','Ajouter ou remplacer la photo (JPG, PNG, WEBP)');const file=el('input');file.type='file';file.accept='image/jpeg,image/png,image/webp';file.dataset.photo=u.key;label.append(file);photo.append(label);inner.append(photo);
    target.append(editor);
  }
}
function articleChanges(){
  const changes={};for(const editor of $('arrival-article-details').querySelectorAll('[data-unit]')){
    const u=units.find(v=>v.key===editor.dataset.unit),fields={};
    for(const input of editor.querySelectorAll('[data-field]'))if(input.value.trim()!==(u.fields[input.dataset.field]||''))fields[input.dataset.field]=input.value.trim();
    if(Object.keys(fields).length)changes[u.key]=fields;
  }return changes;
}
function renderGrouping(){
    const n=Number(count.value),allFree=free(),min=defaultCount();
    if(allFree.length&&(!Number.isInteger(n)||n<min||n>allFree.length)){say('Nombre de Pre-packings compris entre '+min+' et '+allFree.length+'.',true);submit.disabled=true;return;}
    submit.disabled=false;say('');
    const savedTypes=[...$('arrival-pack-types').querySelectorAll('select')].map(e=>e.value);
    const savedGroups=new Map([...$('arrival-units').querySelectorAll('[data-key]')].map(e=>[e.dataset.key,e.value]));
    const groupTypes=$('arrival-pack-types');groupTypes.replaceChildren();$('arrival-units').replaceChildren();
    for(let i=0;i<n;i++){const label=document.createElement('label');label.textContent='Pre-packing '+(i+1)+' — type';const sel=document.createElement('select');sel.required=true;sel.append(makeOption('','Choisir un type'));for(const t of types)sel.append(makeOption(t,t==='Caisse bois'?'Packing bois':t));if(savedTypes[i])sel.value=savedTypes[i];label.append(sel);groupTypes.append(label);}
    const dossierGroups=new Map(),initial=new Map();
    allFree.forEach(u=>{if(!dossierGroups.has(u.dossier))dossierGroups.set(u.dossier,dossierGroups.size);initial.set(u.key,dossierGroups.get(u.dossier));});
    let next=dossierGroups.size;const seen=new Set();
    allFree.forEach(u=>{if(seen.has(u.dossier)&&next<n)initial.set(u.key,next++);seen.add(u.dossier);});
    const oldUsed=new Set([...savedGroups.values()].map(Number));
    const preserve=savedGroups.size===allFree.length&&oldUsed.size===n&&[...oldUsed].every(x=>x>=0&&x<n);

    for(const u of units){const card=document.createElement('div');card.className='receipt-card';
        const info=document.createElement('div'),strong=document.createElement('strong'),meta=document.createElement('small');
        strong.textContent=[u.esi_id||'N° ESI attribué à la validation',u.reference,u.description].filter(Boolean).join(' · ');
        meta.textContent='Dossier '+u.dossier+(u.part_index?' · Partie '+u.part_index+'/'+u.part_total:'');info.append(strong,meta);card.append(info);
        if(u.prepacking){const badge=document.createElement('span');badge.className='badge receipt-done';badge.textContent='Pre-packing existant : '+u.prepacking;card.append(badge);}
        else{const sel=document.createElement('select');sel.dataset.key=u.key;sel.setAttribute('aria-label','Affectation '+(u.esi_id||u.description)+' '+u.key);
            for(let i=0;i<n;i++)sel.append(makeOption(String(i),'Pre-packing '+(i+1)));
            const old=savedGroups.get(u.key);sel.value=preserve&&old!==undefined?old:String(initial.get(u.key));card.append(sel);}
        $('arrival-units').append(card);
    }
}
count.addEventListener('change',renderGrouping);
prep.onclick=async()=>{
    if(busy)return;
    const items=readSelections();invalidate();if(!items.length){say('Indiquez les quantités effectivement reçues.',true);return;}
    if(!form.reportValidity())return;
    if(items.some(r=>!r.projet)){say('Renseignez le projet de chaque ligne sélectionnée.',true);return;}
    invalidate();setBusy(true);say('Préparation des articles et Pre-packings…');
    try{const data=await call(form.dataset.prepare,{version:form.dataset.version,items});
        plan=data.plan;units=data.units;selections=items;
        const remaining=free().length,n=defaultCount();
        $('arrival-plan-info').textContent=units.length+' unité(s) physique(s) · '+remaining+' à affecter à un nouveau Pre-packing · '+(units.length-remaining)+' déjà rattachée(s).';
        count.min=n;count.max=remaining;count.value=n;
        $('arrival-new-options').hidden=remaining===0;
        $('arrival-pack-types').replaceChildren();$('arrival-units').replaceChildren();planBlock.hidden=false;
        renderEditors();renderGrouping();scheduleDuplicates();say('Complétez les fiches articles puis vérifiez la répartition et le type de chaque Pre-packing.');
        planBlock.scrollIntoView({behavior:'smooth',block:'start'});
    }catch(e){say(e.message,true);}finally{setBusy(false);}
};
form.addEventListener('submit',async e=>{
    e.preventDefault();if(busy||!plan)return;
    if(!form.reportValidity())return;
    const groups=[...$('arrival-pack-types').querySelectorAll('select')].map(e=>e.value);
    if(groups.length!==Number(count.value)||groups.some(v=>!v)){say('Choisissez le type de chaque Pre-packing.',true);return;}
    const assignments=[...$('arrival-units').querySelectorAll('[data-key]')].map(e=>({key:e.dataset.key,group:Number(e.value)}));
    const dossierPerGroup=new Map();
    for(const a of assignments){const unit=units.find(u=>u.key===a.key);if(dossierPerGroup.has(a.group)&&dossierPerGroup.get(a.group)!==unit.dossier){say('Séparez les Pre-packings par dossier.',true);return;}dossierPerGroup.set(a.group,unit.dossier);}
    if(dossierPerGroup.size!==groups.length){say('Chaque nouveau Pre-packing doit contenir au moins une unité.',true);return;}
    setBusy(true);clearTimeout(duplicateTimer);
    let review;
    try{
      const previous=visibleToken;review=await checkDuplicates();
      if(!review)throw Error('La préparation a changé. Vérifiez à nouveau les articles.');
      visibleToken=review.token;
      if(matchesUI.hasMatches(review)){
        if(previous!==review.token){say('Des correspondances sont affichées dans les fiches articles. Vérifiez-les avant de valider.',true);setBusy(false);return;}

      }
    }catch(e){say(e.message,true);setBusy(false);return;}
    if(!confirm(matchesUI.hasMatches(review)?'Je confirme avoir vérifié les correspondances : les articles sous des N° ESI différents sont distincts et les statuts sont cohérents. Valider la réception et créer les PDF ?':'Valider la réception physique et créer les bons et étiquettes ?')){setBusy(false);return;}
    const body=new FormData();
    body.append('payload',JSON.stringify({version:form.dataset.version,plan,items:selections,lieu_stockage:$('arrival-location').value.trim(),commentaire:$('arrival-comment').value,groups,assignments,article_details:articleChanges(),duplicate_confirmation:review.token}));
    let bytes=0;for(const f of $('arrival-article-details').querySelectorAll('[data-photo]'))if(f.files.length){const file=f.files[0];bytes+=file.size;if(file.size>15*1024*1024||bytes>40*1024*1024){say('Photos : 15 Mo par fichier, 40 Mo au total.',true);setBusy(false);return;}body.append('photo:'+f.dataset.photo,file);}
    setBusy(true);say('Enregistrement de la réception…');
    try{const data=await call(form.dataset.validate,body);
        location.assign(data.redirect);
    }catch(e){say(e.message,true);setBusy(false);}
});
})();
