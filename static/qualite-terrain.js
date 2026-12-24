(() => {
  'use strict';
  const $ = id => document.getElementById(id);
  const form = $('incident'), dossier = $('dossier'), noDossier = $('noDossier'), note = $('description');
  const draftKey = 'esi-quality-draft-v2:' + form.dataset.owner + ':' + form.dataset.operator;
  const checks = name => [...form.querySelectorAll('input[name="'+name+'"]')];
  let pending = false, lookupSeq = 0, lookupTimer, recognition = null;
  function showStatus(message, bad=false){$('sendStatus').textContent=message;$('sendStatus').className=bad?'error':'status';}
  function remember(){
    try {sessionStorage.setItem(draftKey, JSON.stringify({
      nonce: form.elements.nonce.value, dossier: dossier.value, noDossier: noDossier.checked,
      categories: checks('categories').filter(x=>x.checked).map(x=>x.value),
      activites: checks('activites').filter(x=>x.checked).map(x=>x.value),
      description: note.value, packing_reference: $('reference').value
    }));} catch(e){}
  }
  function restore(){
    try{
      const data=JSON.parse(sessionStorage.getItem(draftKey)||'null');
      if(!data || dossier.value || $('reference').value) return;
      for(const field of ['nonce','dossier','description','packing_reference']) if(typeof data[field]==='string') form.elements[field].value=data[field];
      noDossier.checked=data.noDossier===true;
      for(const name of ['categories','activites']) checks(name).forEach(el=>{el.checked=Array.isArray(data[name])&&data[name].includes(el.value)});
      if(checks('activites').some(x=>x.checked)) checks('activites')[0].closest('details').open=true;

    } catch(e){}
  }
  function syncDossier(){
    dossier.disabled=noDossier.checked;dossier.required=!noDossier.checked;
    if(noDossier.checked) dossier.value='';
    lookupClient();
  }
  function lookupClient(){
    clearTimeout(lookupTimer);const seq=++lookupSeq;const value=dossier.value.trim();$('client').textContent='';
    if(!/^\d{5,8}$/.test(value)||noDossier.checked)return;
    $('client').textContent='Recherche du client…';
    lookupTimer=setTimeout(async()=>{
      try{
        const r=await fetch('/api/qualite-terrain/client?dossier='+encodeURIComponent(value),{cache:'no-store'});
        const data=await r.json();if(seq!==lookupSeq)return;
        $('client').textContent=r.ok?(data.client?'Client : '+data.client:data.ambiguous?'Plusieurs clients : à confirmer par la qualité.':data.unavailable?'Recherche indisponible.':'Client non identifié : à vérifier.'):'Client non vérifié.';
      }catch(e){if(seq===lookupSeq)$('client').textContent='Client non vérifié (connexion).';}
    },350);
  }
  restore();syncDossier();remember();
  dossier.addEventListener('input',lookupClient);noDossier.addEventListener('change',syncDossier);
  form.addEventListener('input',remember);form.addEventListener('change',remember);
  const Speech=window.SpeechRecognition||window.webkitSpeechRecognition;
  if(Speech){
    $('mic').hidden=false;
    $('micHint').textContent='La dictée du navigateur peut utiliser un service externe. Vous pouvez aussi saisir le texte au clavier.';
    $('mic').onclick=()=>{
      if(recognition){recognition.stop();return;}
      try{
        const rec=new Speech();rec.lang='fr-FR';rec.interimResults=false;rec.continuous=true;
        recognition=rec;
        rec.onstart=()=>{$('mic').classList.add('recording');$('micLabel').textContent='Arrêter la dictée';$('speechStatus').textContent='Écoute en cours…';};
        rec.onresult=e=>{
          if(pending)return;
          for(let i=e.resultIndex;i<e.results.length;i++) if(e.results[i].isFinal){
            note.value=(note.value+(note.value?' ':'')+e.results[i][0].transcript.trim()).slice(0,20000);
          }remember();
        };
        rec.onerror=()=>{$('speechStatus').textContent='Dictée indisponible. Utilisez le micro du clavier ou saisissez le texte.';};
        rec.onend=()=>{recognition=null;$('mic').classList.remove('recording');$('micLabel').textContent='Dicter mon observation';if($('speechStatus').textContent==='Écoute en cours…')$('speechStatus').textContent='Relisez la transcription avant l’envoi.';};
        rec.start();
      }catch(e){recognition=null;$('speechStatus').textContent='Dictée indisponible. Utilisez le micro du clavier.';}
    };
  }
  // One camera capture per slot, with a removable preview.
  const photoInputs=[...form.querySelectorAll('.photo-input')];
  const photoUrls=new Map();
  function updatePhoto(input){
    if(photoUrls.has(input.id)){URL.revokeObjectURL(photoUrls.get(input.id));photoUrls.delete(input.id);}
    const img=$(input.id+'Preview'),remove=form.querySelector('[data-remove="'+input.id+'"]');
    const file=input.files[0];
    img.hidden=!file;remove.hidden=!file;
    if(file){const url=URL.createObjectURL(file);photoUrls.set(input.id,url);img.src=url;}else img.removeAttribute('src');
  }
  photoInputs.forEach(input=>{
    input.addEventListener('change',()=>{
      if(input.files[0]?.size>8*1024*1024){input.value='';showStatus('Une photo dépasse 8 Mo.',true);}
      updatePhoto(input);
    });
    form.querySelector('[data-remove="'+input.id+'"]').onclick=()=>{input.value='';updatePhoto(input);};
  });
  document.addEventListener('visibilitychange',()=>{if(document.hidden&&recognition)recognition.stop();});
  window.addEventListener('pagehide',()=>{if(recognition)recognition.abort();});
  form.addEventListener('submit',async e=>{
    e.preventDefault();if(pending)return;
    if(!checks('categories').some(el=>el.checked)){showStatus('Sélectionnez au moins une nature d’incident.',true);checks('categories')[0].focus();return;}
    if(recognition){recognition.stop();showStatus('Attendez la fin de la dictée, relisez puis envoyez.',true);return;}
    if(photoInputs.some(input=>input.files.length>1||[...input.files].some(f=>f.size>8*1024*1024))){showStatus('3 photos de 8 Mo maximum.',true);return;}
    remember();const payload=new FormData(form);pending=true;const disabledBefore=[...form.elements].filter(el=>el.disabled);for(const el of form.elements)el.disabled=true;showStatus('Envoi en cours…');
    try{
      const r=await fetch('/api/qualite-terrain',{method:'POST',headers:{'X-ESI-CSRF':form.dataset.csrf},body:payload,cache:'no-store'});
      if(r.status===401||r.status===403||r.redirected) throw Error('Session expirée. Reconnectez-vous dans un autre onglet puis rechargez cette page (les photos devront être ajoutées de nouveau).');
      let data;try{data=await r.json();}catch(e){throw Error('Envoi non confirmé. Gardez cette page ouverte et réessayez.');}
      if(!r.ok||!data.ok)throw Error(data.error||'Envoi non confirmé.');
      try{sessionStorage.removeItem(draftKey);}catch(e){}
      $('reportNo').textContent=data.numero;form.hidden=true;$('receipt').hidden=false;window.scrollTo(0,0);
    }catch(e){showStatus(e.message==='Failed to fetch'?'Réseau indisponible. Brouillon conservé : réessayez.':e.message,true);}
    finally{pending=false;for(const el of form.elements)el.disabled=disabledBefore.includes(el);}
  });
  $('newReport').onclick=()=>location.assign('/qualite-terrain');
})();
