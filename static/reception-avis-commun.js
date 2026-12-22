(()=>{'use strict';
const form=document.getElementById('common-avis');if(!form)return;
const $=id=>document.getElementById(id);
const lines=$('avis-lines'),feedback=$('avis-feedback'),button=$('avis-submit');
let busy=false,lookupSequence=0,searchSequence=0,duplicateSequence=0,duplicateTimer,visibleToken="";
const matchesUI=window.ESIReceptionMatches;
function message(target,text,isError=false){target.textContent=text;target.classList.toggle('alert',isError);}
function url(base,params){const u=new URL(base,location.origin);for(const [k,v] of Object.entries(params))u.searchParams.set(k,v);return u;}
async function call(input,options={}){const res=await fetch(input,{cache:'no-store',...options});const data=await res.json().catch(()=>({}));if(!res.ok||!data.ok)throw Error(data.error||'Opération non confirmée.');return data;}
function rowData(row){return Object.fromEntries([...row.querySelectorAll('[data-key]')].map(e=>[e.dataset.key,e.value.trim()]));}
function duplicateInput(){return {client:$('avis-client').value.trim(),dossier_ref:$('avis-dossier').value.trim(),items:[...lines.children].map(rowData)};}
function useExisting(row,a){
  if(busy)return;
  if(Number(rowData(row).quantite)!==1){message(feedback,'Pour rattacher un ESI, indiquez une quantité de 1 et créez des lignes distinctes pour le reste.',true);return;}
  if([...lines.children].some(r=>r!==row&&rowData(r).esi_id===a.esi_id)){message(feedback,'Cet article est déjà dans cet avis.',true);return;}
  if(!confirm('Rattacher '+a.esi_id+' au dossier '+a.dossier+' ? Les informations de cette fiche remplaceront les données de la ligne.'))return;
  for(const input of row.querySelectorAll('[data-key]')){
    input.value=input.dataset.key==='quantite'?'1':a[input.dataset.key]||'';input.readOnly=true;
  }
  update();scheduleDuplicates();
}
async function checkDuplicates(){
  const seq=++duplicateSequence;
  const raw=duplicateInput();
  const review=await call(form.dataset.duplicates,{method:'POST',headers:{'X-ESI-CSRF':form.dataset.csrf,'Content-Type':'application/json'},body:JSON.stringify(raw)});
  if(seq!==duplicateSequence)return null;
  [...lines.children].forEach((row,i)=>matchesUI.render(row.querySelector('[data-duplicate-panel]'),review.matches[String(i)]||[],a=>useExisting(row,a)));
  return review;
}
function scheduleDuplicates(){
  ++duplicateSequence;clearTimeout(duplicateTimer);visibleToken='';
  [...lines.children].forEach(row=>matchesUI.render(row.querySelector('[data-duplicate-panel]'),[]));
  if(busy||!$('avis-client').value.trim()||!$('avis-dossier').value.trim()||!duplicateInput().items.some(r=>!r.esi_id&&r.reference))return;
  duplicateTimer=setTimeout(async()=>{try{const r=await checkDuplicates();if(r)visibleToken=r.token;}catch(e){if(!busy)message(feedback,e.message,true);}},650);
}
function metric(row){const x=rowData(row);const val=k=>x[k]===''?null:Number(x[k]);const l=val('longueur_cm'),w=val('largeur_cm'),h=val('hauteur_cm'),p=val('poids_kg');return {qty:Number(x.quantite)||0,vol:l!==null&&w!==null&&h!==null?l*w*h/1e6:0,area:l!==null&&w!==null?l*w/1e4:0,weight:p||0};}
function update(){const all=[...lines.children];let q=0,v=0,s=0,p=0;all.forEach((row,i)=>{const a=metric(row);q+=a.qty;v+=a.vol*a.qty;s+=a.area*a.qty;p+=a.weight*a.qty;const e=row.querySelector('[data-line-title]');e.textContent=rowData(row).esi_id||'Nouvel article '+(i+1);row.querySelector('[data-line-totals]').textContent='Volume unitaire : '+a.vol.toFixed(3)+' m³ · Surface : '+a.area.toFixed(3)+' m²';});$('avis-total-qty').textContent=q;$('avis-total-volume').textContent=v.toFixed(3);$('avis-total-area').textContent=s.toFixed(3);$('avis-total-weight').textContent=p.toFixed(2);}
function add(article=null){if(lines.children.length>=100){message(feedback,'100 lignes maximum.',true);return;}if(article&&[...lines.children].some(r=>rowData(r).esi_id===article.esi_id)){message($('avis-search-feedback'),'Article déjà ajouté.',true);return;}
const row=$('avis-line-template').content.firstElementChild.cloneNode(true);
if(article){for(const input of row.querySelectorAll('[data-key]')){input.value=input.dataset.key==='quantite'?'1':article[input.dataset.key]||'';input.readOnly=true;}}
else {row.querySelector('[data-key="dossier"]').value=$('avis-dossier').value.trim();row.querySelector('[data-key="projet"]').value=$('avis-project').value.trim();}
const panel=matchesUI.panel();panel.dataset.duplicatePanel='';row.append(panel);row.querySelector('[data-remove]').onclick=()=>{row.remove();update();scheduleDuplicates();};row.addEventListener('input',e=>{update();if(['reference','dossier','esi_id'].includes(e.target.dataset.key))scheduleDuplicates();});lines.append(row);update();scheduleDuplicates();}
$('avis-add').onclick=()=>add();
$('avis-client').addEventListener('input',scheduleDuplicates);$('avis-dossier').addEventListener('input',scheduleDuplicates);
$('avis-dossier').addEventListener('change',async()=>{const seq=++lookupSequence,d=$('avis-dossier').value.trim(),target=$('avis-dossier-feedback');if(!d)return;message(target,'Vérification du dossier…');if(!$('avis-search-dossier').value)$('avis-search-dossier').value=d;
try{const x=await call(url(form.dataset.look,{dossier:d}));if(seq!==lookupSequence)return;if(x.client){if($('avis-client').value&&$('avis-client').value.toLowerCase()!==x.client.toLowerCase()){message(target,'Le client connu de ce dossier est '+x.client+'. Vérifiez votre sélection.',true);return;}$('avis-client').value=x.client;}if(!$('avis-project').value)$('avis-project').value=x.projet||'';if(x.coordinateur&&(!$('avis-coordinateur').value||$('avis-coordinateur').value===$('avis-coordinateur').defaultValue))$('avis-coordinateur').value=x.coordinateur;message(target,'Dossier vérifié.');scheduleDuplicates();}catch(e){if(seq===lookupSequence)message(target,e.message,true);}});
$('avis-search-button').onclick=async()=>{const seq=++searchSequence,d=$('avis-search-dossier').value.trim()||$('avis-dossier').value.trim(),c=$('avis-client').value.trim(),target=$('avis-search-feedback'),results=$('avis-results');results.replaceChildren();if(!d||!c){message(target,'Renseignez le dossier et le client.',true);return;}message(target,'Recherche…');try{const x=await call(url(form.dataset.articles,{dossier:d,client:c,q:$('avis-search').value.trim()}));if(seq!==searchSequence)return;message(target,x.items.length?x.more?'100 premiers résultats. Affinez la recherche.':x.items.length+' article(s).':'Aucun article trouvé.');for(const a of x.items){const row=document.createElement('div');row.className='avis-search-result';const label=document.createElement('span');label.textContent=[a.esi_id,a.reference,a.description,a.projet].filter(Boolean).join(' · ');const b=document.createElement('button');b.type='button';b.className='quiet';b.textContent='Ajouter';b.onclick=()=>add(a);row.append(label,b);results.append(row);}}catch(e){if(seq===searchSequence)message(target,e.message,true);}};
$('avis-search').onkeydown=e=>{if(e.key==='Enter'){e.preventDefault();$('avis-search-button').click();}};
form.addEventListener('submit',async e=>{e.preventDefault();if(busy||!form.reportValidity())return;const files=[...$('avis-files').files];if(files.length>20){message(feedback,'20 pièces jointes maximum.',true);return;}const raw=Object.fromEntries(new FormData(form));raw.expediteur=Object.fromEntries(['nom','contact','adresse'].map(k=>[k,raw['expediteur_'+k]]));raw.transporteur=Object.fromEntries(['nom','contact','adresse','reference'].map(k=>[k,raw['transporteur_'+k]]));raw.items=[...lines.children].map(rowData);
if(!raw.items.length){message(feedback,'Ajoutez au moins une marchandise.',true);return;}
if(raw.items.some(r=>!r.esi_id&&!r.reference&&!r.description)){message(feedback,'Renseignez une référence ou une désignation sur chaque ligne.',true);return;}if(raw.items.some(r=>!r.projet&&!raw.projet)){message(feedback,'Renseignez le projet de chaque ligne.',true);return;}
busy=true;button.disabled=true;clearTimeout(duplicateTimer);
try{
  const previous=visibleToken,submitted=JSON.stringify(duplicateInput()),review=await checkDuplicates();
  if(!review||submitted!==JSON.stringify(duplicateInput()))throw Error('La saisie a changé. Vérifiez les correspondances.');
  visibleToken=review.token;
  if(matchesUI.hasMatches(review)){
    if(previous!==review.token){message(feedback,'Des correspondances sont affichées sous les lignes. Vérifiez-les avant de valider.',true);busy=false;button.disabled=false;return;}
    if(!confirm('Confirmez-vous que les nouvelles marchandises signalées sont différentes des articles existants ?')){busy=false;button.disabled=false;return;}
    raw.duplicate_confirmation=review.token;
  }
}catch(err){message(feedback,err.message,true);busy=false;button.disabled=false;return;}
const body=new FormData();body.append('csrf',form.dataset.csrf);body.append('avis',JSON.stringify(raw));for(const file of files)body.append('files',file);busy=true;button.disabled=true;message(feedback,'Création en cours…');
try{const x=await call(form.dataset.save,{method:'POST',headers:{'X-ESI-CSRF':form.dataset.csrf},body});message(feedback,'Avis '+x.id+' créé.');form.querySelectorAll('input,textarea,button,select').forEach(e=>e.disabled=true);const next=document.createElement('a');next.className='primary';next.href=form.dataset.scope==='pymo'?'/agent-pymo/receptions':'/gestion-reception';next.textContent='Voir les réceptions';feedback.append(' ',next);}catch(err){message(feedback,err.message,true);busy=false;button.disabled=false;}});
add();if($('avis-dossier').value.trim())$('avis-dossier').dispatchEvent(new Event('change'));
})();