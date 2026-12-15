const esc=v=>String(v??'').replace(/[&<>"']/g,x=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[x]));
let CAISSES=[];let SELECTED=null;let LAST_QUOTE=null;let WEEK_START=startOfWeek(new Date());
const euro=v=>Number(v||0).toLocaleString('fr-FR',{minimumFractionDigits:2,maximumFractionDigits:2})+' €';
const norm=s=>String(s||'').toLowerCase().replaceAll(' ','_').replace('é','e').replace('ê','e').replace('è','e').replace('à','a');
async function api(url,opt){const r=await fetch(url,opt);const data=await r.json();if(!r.ok){alert(data.error||"Erreur caisserie");throw new Error(data.error||"Erreur caisserie");}return data;}
async function loadCaisses(){CAISSES=await api('/api/caisserie/caisses');return CAISSES;}
function card(c){return `<div class="card ${esc(norm(c.statut))}" data-caisse-id="${esc(c.id)}"><h4>${esc(c.numero_dossier||'-')} - ${esc(c.numero_colis||'-')}</h4><p>${esc(c.client||'-')}</p><p>${esc(c.longueur||'-')} × ${esc(c.largeur||'-')} × ${esc(c.hauteur||'-')} cm</p><span class="badge">${esc(c.statut)}</span></div>`}
async function initDevis(){await loadPrices();}
async function loadPrices(){const p=await api('/api/caisserie/prices');const labels={cp_m2:'CP €/m²',barres_ml:'Barres €/ml',chevrons_ml:'Chevrons €/ml',consommables:'Consommables €',taux_horaire:'Main œuvre €/h',heures:'Temps h',frais_generaux:'Frais généraux %',marge:'Marge %'};const box=document.getElementById('priceForm');if(box)box.innerHTML=Object.entries(labels).map(([k,l])=>`<label>${l}<input id="price_${esc(k)}" type="number" step="0.01" value="${esc(p[k]??'')}"></label>`).join('');}
async function savePrices(){const keys=['cp_m2','barres_ml','chevrons_ml','consommables','taux_horaire','heures','frais_generaux','marge'];let data={};keys.forEach(k=>data[k]=document.getElementById('price_'+k).value);await api('/api/caisserie/prices',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(data)});alert('Tarifs enregistrés');}
async function calculateQuote(){const form=document.getElementById('devisForm');const data=Object.fromEntries(new FormData(form).entries());LAST_QUOTE={...data};const q=await api('/api/caisserie/devis',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(data)});LAST_QUOTE.prix_achat=q.prix_achat;LAST_QUOTE.prix_cession=q.prix_cession;document.getElementById('quoteResult').innerHTML=`<div class="box"><h3>Prix de cession estimé</h3><div class="quote-total">${euro(q.prix_cession)}</div><p>Prix achat / revient : <strong>${euro(q.prix_achat)}</strong></p></div><table class="table"><tr><th>Matière</th><th>Quantité</th></tr><tr><td>CP</td><td>${q.matieres.cp_m2} m²</td></tr><tr><td>Barres</td><td>${q.matieres.barres_ml} ml</td></tr><tr><td>Chevrons</td><td>${q.matieres.chevrons_ml} ml</td></tr></table><table class="table"><tr><th>Poste</th><th>Total</th></tr>${Object.entries(q.detail).map(([k,v])=>`<tr><td>${esc(k)}</td><td>${euro(v)}</td></tr>`).join('')}</table>`;}
let ATELIER_FILTER='';
function filterAtelier(filter){ATELIER_FILTER=filter;renderAtelier();}
function renderAtelier(){
 const query=(document.getElementById('atelierSearch')?.value||'').trim().toLowerCase();
 const items=CAISSES.filter(c=>(!ATELIER_FILTER||c.statut===ATELIER_FILTER)&&[c.id,c.numero_dossier,c.numero_colis,c.client,c.type_caisse,c.charge_projet].join(' ').toLowerCase().includes(query));
 const box=document.getElementById('atelierList');if(!box)return;
 box.innerHTML=items.map(card).join('')||'<div class="empty">Aucune caisse correspondante</div>';
 box.querySelectorAll('[data-caisse-id]').forEach(el=>{el.tabIndex=0;el.setAttribute('role','button');el.classList.toggle('selected',el.dataset.caisseId===SELECTED);el.addEventListener('click',()=>selectAtelier(el.dataset.caisseId));el.addEventListener('keydown',e=>{if(e.key==='Enter'||e.key===' '){e.preventDefault();selectAtelier(el.dataset.caisseId);}});});
 document.querySelectorAll('#atelierFilters button').forEach(b=>{const on=b.dataset.filter===ATELIER_FILTER;b.classList.toggle('active',on);b.setAttribute('aria-pressed',String(on));});
 const stats=document.getElementById('atelierStats');if(stats)stats.innerHTML=[['Total',CAISSES.length,'total'],['À fabriquer',CAISSES.filter(c=>c.statut==='A créer').length,'todo'],['En cours',CAISSES.filter(c=>c.statut==='En cours').length,'progress'],['Prêtes',CAISSES.filter(c=>c.statut==='Caisse prête').length,'ready'],['Annulées',CAISSES.filter(c=>c.statut==='Annulée').length,'cancelled']].map(([label,n,cls])=>`<div class="stat ${cls}">${label}<strong>${n}</strong></div>`).join('');
}
async function loadAtelier(filter=ATELIER_FILTER){ATELIER_FILTER=filter;await loadCaisses();renderAtelier();}
async function selectAtelier(id){SELECTED=id;document.querySelectorAll('#atelierList [data-caisse-id]').forEach(el=>el.classList.toggle('selected',el.dataset.caisseId===id));const c=CAISSES.find(x=>x.id===id)||await api('/api/caisserie/caisses/'+encodeURIComponent(id));const debit=await api('/api/caisserie/caisses/'+encodeURIComponent(id)+'/debit');const box=document.getElementById('atelierDetail');if(!box||SELECTED!==id)return;box.classList.remove('empty');box.innerHTML=`<div class="detail-grid"><div class="box"><h3>${esc(c.id)} • ${esc(c.numero_dossier||'-')} - ${esc(c.numero_colis||'-')}</h3><p><b>Client :</b> ${esc(c.client||'-')}</p><p><b>Chargé :</b> ${esc(c.charge_projet||'-')}</p><p><b>Type :</b> ${esc(c.type_caisse||'-')}</p><p><b>Bons d’entrée / nature marchandises :</b> ${esc(c.nature_marchandises||'-')}</p><p><b>Dims int :</b> ${esc(c.longueur||'-')} × ${esc(c.largeur||'-')} × ${esc(c.hauteur||'-')} cm</p><p><b>Délai :</b> ${esc(c.delai_demande||'-')}</p></div><div class="box"><div class="form-grid"><label>Nom scieur<input id="edit_nom_scieur" value="${esc(c.nom_scieur||'')}"></label><label>Temps (en h)<input id="edit_temps_scieur" type="number" step="0.25" value="${esc(c.temps_scieur||'')}"></label><label>Nom barreur<input id="edit_nom_barreur" value="${esc(c.nom_barreur||'')}"></label><label>Temps (en h)<input id="edit_temps_barreur" type="number" step="0.25" value="${esc(c.temps_barreur||'')}"></label><label class="full">Date prévue<input id="edit_date" type="date" value="${esc(c.date_prevue||'')}"></label><label class="full">Commentaire<textarea id="edit_commentaire">${esc(c.commentaire_atelier||'')}</textarea></label></div><button class="secondary" onclick="saveAtelier()">Enregistrer</button></div></div><p><b>Statut actuel :</b> ${esc(c.statut)}</p><div class="filters atelier-status">${[['A créer','À créer','todo'],['En cours','En cours','progress'],['Caisse prête','Caisse prête','ready'],['Annulée','Annulée','cancelled']].map(([st,label,cls])=>`<button type="button" class="${c.statut===st?'current '+cls:''}" aria-pressed="${c.statut===st}" onclick="setStatus('${st}')">${c.statut===st?'✓ ':''}${label}</button>`).join('')}</div><h3>Dimensions extérieures</h3>${debit.ok?`<div class="box">${debit.dims_ext.longueur} × ${debit.dims_ext.largeur} × ${debit.dims_ext.hauteur} cm</div>`:`<div class="empty">${esc(debit.message)}</div>`}<h3>Fiche de débit</h3><div class="table-scroll"><table class="table"><tr><th>Famille</th><th>Pièce</th><th>Qté</th><th>Longueur</th><th>Largeur</th><th>Ép.</th></tr>${(debit.lignes||[]).map(l=>`<tr><td>${esc(l.famille)}</td><td>${esc(l.piece)}</td><td>${esc(l.quantite)}</td><td>${esc(l.longueur)}</td><td>${esc(l.largeur)}</td><td>${esc(l.epaisseur)}</td></tr>`).join('')}</table></div>`;}
async function saveAtelier(){await api('/api/caisserie/caisses/'+encodeURIComponent(SELECTED),{method:'PUT',headers:{'Content-Type':'application/json'},body:JSON.stringify({nom_scieur:document.getElementById('edit_nom_scieur').value,temps_scieur:document.getElementById('edit_temps_scieur').value,nom_barreur:document.getElementById('edit_nom_barreur').value,temps_barreur:document.getElementById('edit_temps_barreur').value,date_prevue:document.getElementById('edit_date').value,commentaire_atelier:document.getElementById('edit_commentaire').value})});await loadAtelier();await selectAtelier(SELECTED);}
async function setStatus(st){const id=SELECTED;try{await api('/api/caisserie/caisses/'+encodeURIComponent(id)+'/status',{method:'PATCH',headers:{'Content-Type':'application/json'},body:JSON.stringify({statut:st})});}finally{await loadAtelier();if(SELECTED===id)await selectAtelier(id);}}
async function initSuperviseur(){const s=await api('/api/caisserie/stats');document.getElementById('statsCards').innerHTML=[['Total',s.total],['À créer',s.a_creer],['En cours',s.en_cours],['Prêtes',s.pretes],['Retards',s.retards]].map(x=>`<div class="stat">${x[0]}<strong>${x[1]}</strong></div>`).join('');document.getElementById('materialStats').innerHTML=`<table class="table"><tr><th>Matière</th><th>Cumul caisses prêtes</th></tr><tr><td>CP</td><td>${s.matieres.cp_m2} m²</td></tr><tr><td>Barres</td><td>${s.matieres.barres_ml} ml</td></tr><tr><td>Chevrons</td><td>${s.matieres.chevrons_ml} ml</td></tr><tr><td>Autres</td><td>${s.matieres.autres}</td></tr></table>`;document.getElementById('typeStats').innerHTML=`<table class="table"><tr><th>Type</th><th>Nombre</th></tr>${Object.entries(s.par_type).map(([k,v])=>`<tr><td>${esc(k)}</td><td>${esc(v)}</td></tr>`).join('')}</table>`;}

let PLANNING_MODE = 'week';
let CURRENT_MONTH = new Date(WEEK_START);

function startOfWeek(d){
  const x = new Date(d);
  const day = (x.getDay() + 6) % 7;
  x.setDate(x.getDate() - day);
  x.setHours(0,0,0,0);
  return x;
}

function addDays(d,n){
  const x = new Date(d);
  x.setDate(x.getDate() + n);
  return x;
}

function iso(d){
  const y = d.getFullYear();
  const m = String(d.getMonth() + 1).padStart(2,'0');
  const day = String(d.getDate()).padStart(2,'0');
  return `${y}-${m}-${day}`;
}

function planningDate(c){
  return c.date_prevue || c.delai_demande || '';
}

function planningStatusClass(statut){
  if(statut === 'A créer') return 'planning-a-creer';
  if(statut === 'En cours') return 'planning-en-cours';
  if(statut === 'Caisse prête') return 'planning-prete';
  if(statut === 'Annulée') return 'planning-annulee';
  return 'planning-default';
}

function planningStatusColor(statut){
  if(statut === 'A créer') return '#2563eb';
  if(statut === 'En cours') return '#f97316';
  if(statut === 'Caisse prête') return '#16a34a';
  if(statut === 'Annulée') return '#64748b';
  return '#0284c7';
}

function planningEvent(c){
  return `<div class="event ${planningStatusClass(c.statut)}" style="background:${planningStatusColor(c.statut)};color:white;">
    <b>${esc(c.numero_dossier || '-')} - ${esc(c.numero_colis || '-')}</b><br>
    ${esc(c.client || '-')}
  </div>`;
}

async function initPlanning(){
  await loadCaisses();
  renderPlanning();
}

function setPlanningMode(mode){
  PLANNING_MODE = mode;
  renderPlanning();
}

function changePeriod(direction){
  if(PLANNING_MODE === 'month'){
    CURRENT_MONTH.setMonth(CURRENT_MONTH.getMonth() + direction);
  }else{
    WEEK_START = addDays(WEEK_START, direction * 7);
    CURRENT_MONTH = new Date(WEEK_START);
  }
  renderPlanning();
}

function changeWeek(n){
  WEEK_START = addDays(WEEK_START, n);
  CURRENT_MONTH = new Date(WEEK_START);
  renderPlanning();
}

function filteredItemsForDate(dateIso, q){
  return CAISSES
    .filter(c => planningDate(c) === dateIso)
    .filter(c => JSON.stringify(c).toLowerCase().includes(q));
}

function renderPlanning(){
  const grid = document.getElementById('planningGrid');
  if(!grid) return;

  const q = (document.getElementById('searchPlanning')?.value || '').toLowerCase();

  const btnWeek = document.getElementById('btnWeek');
  const btnMonth = document.getElementById('btnMonth');
  if(btnWeek) btnWeek.classList.toggle('active', PLANNING_MODE === 'week');
  if(btnMonth) btnMonth.classList.toggle('active', PLANNING_MODE === 'month');

  if(PLANNING_MODE === 'month'){
    renderPlanningMonth(grid, q);
  }else{
    renderPlanningWeek(grid, q);
  }
}

function renderPlanningWeek(grid, q){
  const label = document.getElementById('weekLabel');
  if(label) label.textContent = `Semaine du ${WEEK_START.toLocaleDateString('fr-FR')}`;

  grid.className = 'planning planning-week';

  grid.innerHTML = [0,1,2,3,4].map(i=>{
    const d = addDays(WEEK_START, i);
    const dayItems = filteredItemsForDate(iso(d), q);
    return `<div class="day">
      <h3>${d.toLocaleDateString('fr-FR',{weekday:'long',day:'2-digit',month:'2-digit'})}</h3>
      ${dayItems.map(planningEvent).join('') || '<div class="empty">Libre</div>'}
    </div>`;
  }).join('');
}

function renderPlanningMonth(grid, q){
  const year = CURRENT_MONTH.getFullYear();
  const month = CURRENT_MONTH.getMonth();
  const firstDay = new Date(year, month, 1);
  const lastDay = new Date(year, month + 1, 0);
  const start = startOfWeek(firstDay);
  const end = addDays(startOfWeek(lastDay), 6);

  const label = document.getElementById('weekLabel');
  if(label) label.textContent = CURRENT_MONTH.toLocaleDateString('fr-FR',{month:'long',year:'numeric'});

  grid.className = 'planning planning-month';

  const heads = ['Lun','Mar','Mer','Jeu','Ven','Sam','Dim']
    .map(h => `<div class="month-head">${h}</div>`)
    .join('');

  const days = [];
  for(let d = new Date(start); d <= end; d = addDays(d, 1)){
    days.push(new Date(d));
  }

  const cells = days.map(d=>{
    const isCurrentMonth = d.getMonth() === month;
    const dayItems = filteredItemsForDate(iso(d), q);
    return `<div class="day month-day" style="${isCurrentMonth ? '' : 'opacity:.45;'}">
      <h3>${d.toLocaleDateString('fr-FR',{day:'2-digit',month:'2-digit'})}</h3>
      ${dayItems.map(planningEvent).join('') || '<div class="empty">Libre</div>'}
    </div>`;
  }).join('');

  grid.innerHTML = heads + cells;
}

document.addEventListener('DOMContentLoaded',()=>{const p=document.body.dataset.page;if(p==='devis')initDevis();if(p==='caisserie')api('/api/caisserie/reconcile',{method:'POST'}).catch(()=>{}).then(()=>loadAtelier('')).then(()=>{const id=new URLSearchParams(location.search).get('caisse');if(id&&CAISSES.some(c=>c.id===id))selectAtelier(id);});if(p==='superviseur')initSuperviseur();if(p==='planning')initPlanning();});

