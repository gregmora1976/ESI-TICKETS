/* Agent PYMO : préparation et confirmation explicite d'une réception physique. */
(()=>{'use strict';
const form=document.getElementById('pymo-arrival-form');if(!form)return;
const $=id=>document.getElementById(id);
const rows=[...form.querySelectorAll('[data-row-index]')].filter(r=>Number(r.dataset.remaining)>0);
const prep=$('arrival-prepare'),submit=$('arrival-validate'),planBlock=$('arrival-plan'),count=$('arrival-package-count'),message=$('arrival-message');
let plan=null,units=[],selections=[],busy=false;
const types=['Softpack','Carton','Caisse bois'];
function say(t,error=false){message.textContent=t;message.classList.toggle('alert',error);}
function invalidate(){plan=null;units=[];selections=[];planBlock.hidden=true;$('arrival-pack-types').replaceChildren();$('arrival-units').replaceChildren();count.min=0;count.max=0;count.value=0;}
function readSelections(){
    return rows.map(r=>({index:Number(r.dataset.rowIndex),quantite_recue:Number(r.querySelector('[data-arrival-qty]').value),
        projet:r.querySelector('[data-arrival-project]').value.trim(),parts:Number(r.querySelector('[data-arrival-parts]').value)})).filter(r=>r.quantite_recue>0);
}
function setBusy(on){busy=on;prep.disabled=on;submit.disabled=on;$('arrival-all').disabled=on;
    form.querySelectorAll('input,textarea,select').forEach(e=>{if(!e.readOnly)e.disabled=on;});
}
rows.forEach(r=>r.addEventListener('input',()=>{invalidate();say('');}));
$('arrival-all').onclick=()=>{rows.forEach(r=>{r.querySelector('[data-arrival-qty]').value=r.dataset.remaining;});invalidate();say('');};
async function call(url,body){
    const res=await fetch(url,{method:'POST',headers:{'Content-Type':'application/json','X-ESI-CSRF':form.dataset.csrf},body:JSON.stringify(body),cache:'no-store'});
    const data=await res.json().catch(()=>({}));if(!res.ok||!data.ok)throw Error(data.error||'Opération non confirmée. Actualisez avant de réessayer.');return data;
}
function makeOption(value,text){const o=document.createElement('option');o.value=value;o.textContent=text;return o;}
function free(){return units.filter(u=>!u.prepacking);}
function defaultCount(){return new Set(free().map(u=>u.dossier)).size;}
function renderGrouping(){
    const n=Number(count.value),allFree=free(),min=defaultCount();
    if(allFree.length&&(!Number.isInteger(n)||n<min||n>allFree.length)){say('Nombre de Pre-packings compris entre '+min+' et '+allFree.length+'.',true);submit.disabled=true;return;}
    submit.disabled=false;say('');
    const savedTypes=[...$('arrival-pack-types').querySelectorAll('select')].map(e=>e.value);
    const savedGroups=new Map([...$('arrival-units').querySelectorAll('[data-key]')].map(e=>[e.dataset.key,e.value]));
    const groupTypes=$('arrival-pack-types');groupTypes.replaceChildren();$('arrival-units').replaceChildren();
    for(let i=0;i<n;i++){const label=document.createElement('label');label.textContent='Pre-packing '+(i+1)+' — type';const sel=document.createElement('select');sel.required=true;sel.append(makeOption('','Choisir un type'));for(const t of types)sel.append(makeOption(t,t==='Caisse bois'?'Packing bois':t));if(savedTypes[i])sel.value=savedTypes[i];label.append(sel);groupTypes.append(label);}
    const dossierGroups=new Map();
    allFree.forEach(u=>{if(!dossierGroups.has(u.dossier))dossierGroups.set(u.dossier,dossierGroups.size);});
    for(const u of units){const card=document.createElement('div');card.className='receipt-card';
        const info=document.createElement('div'),strong=document.createElement('strong'),meta=document.createElement('small');
        strong.textContent=[u.esi_id||'N° ESI attribué à la validation',u.reference,u.description].filter(Boolean).join(' · ');
        meta.textContent='Dossier '+u.dossier+(u.part_index?' · Partie '+u.part_index+'/'+u.part_total:'');info.append(strong,meta);card.append(info);
        if(u.prepacking){const badge=document.createElement('span');badge.className='badge receipt-done';badge.textContent='Pre-packing existant : '+u.prepacking;card.append(badge);}
        else{const sel=document.createElement('select');sel.dataset.key=u.key;sel.setAttribute('aria-label','Affectation '+(u.esi_id||u.description)+' '+u.key);
            for(let i=0;i<n;i++)sel.append(makeOption(String(i),'Pre-packing '+(i+1)));
            const old=savedGroups.get(u.key);sel.value=old!==undefined&&Number(old)<n?old:String(dossierGroups.get(u.dossier));card.append(sel);}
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
        renderGrouping();say('Vérifiez la répartition et le type de chaque Pre-packing.');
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
    if(!confirm('Valider la réception physique et créer les bons et étiquettes ?'))return;
    setBusy(true);say('Enregistrement de la réception…');
    try{const data=await call(form.dataset.validate,{version:form.dataset.version,plan,items:selections,lieu_stockage:$('arrival-location').value.trim(),commentaire:$('arrival-comment').value,groups,assignments});
        location.assign(data.redirect);
    }catch(e){invalidate();say(e.message,true);setBusy(false);}
});
})();
