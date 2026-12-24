(() => {
  'use strict';
  const $ = id => document.getElementById(id);
  const form = $('incident'), dossier = $('dossier'), noDossier = $('noDossier'), note = $('description');
  const draftKey = 'esi-quality-draft-v2:' + form.dataset.owner + ':' + form.dataset.operator;
  const checks = name => [...form.querySelectorAll('input[name="'+name+'"]')];
  let pending = false, lookupSeq = 0, lookupTimer, recognition = null, stream = null, qrGeneration = 0;
  function showStatus(message, bad=false){$('sendStatus').textContent=message;$('sendStatus').className=bad?'error':'status';}
  function remember(){
    try {sessionStorage.setItem(draftKey, JSON.stringify({
      nonce: form.elements.nonce.value, dossier: dossier.value, noDossier: noDossier.checked,
      categories: checks('categories').filter(x=>x.checked).map(x=>x.value),
      activites: checks('activites').filter(x=>x.checked).map(x=>x.value),
      description: note.value, reference: $('reference').value
    }));} catch(e){}
  }
  function restore(){
    try{
      const data=JSON.parse(sessionStorage.getItem(draftKey)||'null');
      if(!data || dossier.value || $('reference').value) return;
      for(const field of ['nonce','dossier','description','reference']) if(typeof data[field]==='string') form.elements[field].value=data[field];
      noDossier.checked=data.noDossier===true;
      for(const name of ['categories','activites']) checks(name).forEach(el=>{el.checked=Array.isArray(data[name])&&data[name].includes(el.value)});
      if(checks('activites').some(x=>x.checked)) checks('activites')[0].closest('details').open=true;
      if($('reference').value) $('refDetails').open=true;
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
  // Native QR scanning where supported. Existing ESI scan workflow remains the fallback.
  function stopQR(){
    qrGeneration++; if(stream)stream.getTracks().forEach(t=>t.stop());stream=null;$('qrVideo').srcObject=null;$('qrVideo').hidden=true;$('qrButton').textContent='Scanner un QR code';
  }
  function useReference(raw){
    let ref=raw.trim();
    try{
      const url=new URL(ref,location.origin);
      if(url.origin===location.origin && /^\/(article|pre-packing|colis)\/[^/]+\/?$/.test(url.pathname)) ref=decodeURIComponent(url.pathname.split('/')[2]);
      else if(url.origin===location.origin && url.pathname==='/operateur')ref=url.searchParams.get('packing')||'';
      else if(/^https?:\/\//i.test(ref)) return false;
    }catch(e){return false;}
    if(!/^(?:ESI-\d{1,12}|(?:C-)?\d{5,8}-[A-Za-z0-9-]{1,60})$/i.test(ref))return false;
    $('reference').value=ref.toUpperCase();
    const m=ref.match(/^(?:C-)?(\d{5,8})-/i);
    if(m&&!dossier.value&&!noDossier.checked){dossier.value=m[1];lookupClient();}
    remember();return true;
  }
  if('BarcodeDetector' in window && navigator.mediaDevices?.getUserMedia){
    $('qrButton').hidden=false;
    $('qrButton').onclick=async()=>{
      if(stream){stopQR();return;}
      const gen=++qrGeneration;
      try{
        const detector=new BarcodeDetector({formats:['qr_code']});
        const media=await navigator.mediaDevices.getUserMedia({video:{facingMode:{ideal:'environment'}},audio:false});
        if(gen!==qrGeneration){media.getTracks().forEach(t=>t.stop());return;}
        stream=media;$('qrVideo').srcObject=media;$('qrVideo').hidden=false;$('qrButton').textContent='Arrêter le scan';await $('qrVideo').play();
        const tick=async()=>{
          if(gen!==qrGeneration)return;
          try{
            const codes=await detector.detect($('qrVideo'));
            if(gen!==qrGeneration)return;
            if(codes.length){if(useReference(codes[0].rawValue)){stopQR();$('qrHint').textContent='Référence récupérée : à vérifier.';return;}$('qrHint').textContent='Code non reconnu : saisissez la référence imprimée.';stopQR();return;}
            requestAnimationFrame(tick);
          }catch(e){stopQR();$('qrHint').textContent='Scan indisponible : saisissez la référence imprimée.';}
        };tick();
      }catch(e){stopQR();$('qrHint').textContent='Caméra indisponible : saisissez la référence imprimée.';}
    };
  }
  document.addEventListener('visibilitychange',()=>{if(document.hidden){stopQR();if(recognition)recognition.stop();}});
  window.addEventListener('pagehide',()=>{stopQR();if(recognition)recognition.abort();});
  form.addEventListener('submit',async e=>{
    e.preventDefault();if(pending)return;
    if(!checks('categories').some(el=>el.checked)){showStatus('Sélectionnez au moins une nature d’incident.',true);checks('categories')[0].focus();return;}
    if(recognition){recognition.stop();showStatus('Attendez la fin de la dictée, relisez puis envoyez.',true);return;}
    if($('photos').files.length>3||[...$('photos').files].some(f=>f.size>8*1024*1024)){showStatus('3 photos de 8 Mo maximum.',true);return;}
    stopQR();remember();const payload=new FormData(form);pending=true;const disabledBefore=[...form.elements].filter(el=>el.disabled);for(const el of form.elements)el.disabled=true;showStatus('Envoi en cours…');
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
