(() => {
  'use strict';
  const form=document.getElementById('operatorIdentity');
  const change=document.getElementById('changeOperator');
  const control=form||change;
  if(!control)return;
  // Same storage entry as the existing scanner, scoped to this authenticated ESI account.
  const key='esi.packing.operator.v1.'+control.dataset.owner;
  const status=document.getElementById('identityStatus');
  const message=text=>{status.hidden=false;status.textContent=text;status.className='error';};
  const forget=()=>{try{localStorage.removeItem(key);}catch(e){}};
  async function identify(payload){
    const r=await fetch('/api/operateur/identify',{method:'POST',headers:{'Content-Type':'application/json','X-ESI-CSRF':control.dataset.csrf},body:JSON.stringify(payload),cache:'no-store'});
    if(r.status===401||r.status===403||r.redirected)throw Error('Session expirée. Reconnectez-vous.');
    const data=await r.json();if(!r.ok||!data.ok)throw Error(data.error||'Identification indisponible.');
  }
  if(form){
    const first=document.getElementById('operatorFirst'),last=document.getElementById('operatorLast'),remember=document.getElementById('operatorRemember'),submit=document.getElementById('operatorContinue');
    try{
      const data=JSON.parse(localStorage.getItem(key)||'null');
      if(data&&typeof data.prenom==='string'&&typeof data.nom==='string'&&data.prenom.trim()&&data.nom.trim()&&data.prenom.length<=100&&data.nom.length<=100){
        first.value=data.prenom;last.value=data.nom;
      }
    }catch(e){}
    remember.onchange=()=>{if(!remember.checked)forget();};
    form.addEventListener('submit',async e=>{
      e.preventDefault();if(submit.disabled)return;
      const data={prenom:first.value.trim(),nom:last.value.trim()};
      if(!data.prenom||!data.nom){message('Nom et prénom obligatoires.');return;}
      submit.disabled=true;
      try{
        await identify(data);
        try{if(remember.checked)localStorage.setItem(key,JSON.stringify(data));else forget();}catch(e){}
        location.reload();
      }catch(e){message(e.message);submit.disabled=false;}
    });
  }
  if(change)change.addEventListener('click',async()=>{
    if(change.disabled)return;
    const incident=document.getElementById('incident');
    if(incident&&!incident.hidden&&!confirm('Changer d’opérateur ? Le brouillon texte restera associé à votre nom, les photos sélectionnées devront être ajoutées de nouveau.'))return;
    change.disabled=true;
    try{await identify({clear:true});forget();location.reload();}
    catch(e){message(e.message);change.disabled=false;}
  });
})();
