/* ESI CONSTATS — camera, gallery, classification and read-only viewer. */
(() => {
  'use strict';
  const $ = id => document.getElementById(id);
  const config = $('constatConfig');
  const root = config.dataset.root;
  const token = config.dataset.token;
  const pending = config.dataset.pending;
  const removedPrefix = config.dataset.discarded || 'Écartée : ';
  const editable = config.dataset.editable === '1';
  const gallery = $('gallery');
  const categoryLabel = value => value === 'État général' ? 'Objet' : value;
  const path = id => root + '/photo/' + encodeURIComponent(id);
  const selected = new Set(), groups = new Map(), queue = [], failed = [];
  let stream = null, opening = false, taking = false, preview = null, previewURL = '';
  let cameraGeneration = 0, sessionCount = 0, uploading = false, mutating = false;
  let dockMode = 'capture', viewerCards = [], viewerIndex = 0, showOriginal = false;
  const allCards = () => [...gallery.querySelectorAll('.photo-entry')];
  const cards = () => allCards().filter(card => !card.dataset.local);
  const pendingCards = () => cards().filter(card => card.dataset.cat === pending);
  const activeFilter = () => $('filter').value;
  const counts = () => allCards().reduce((result, card) => {
    const category = card.dataset.cat;
    result[category] = (result[category] || 0) + 1;
    return result;
  }, Object.create(null));
  let lastOrder = Math.max(0, ...allCards().map(c => Number(c.dataset.order)||0),
    ...[...document.querySelectorAll('.discarded-photo')].map(c => Number(c.dataset.order)||0));
  const pendingUploads = () => queue.length + Number(uploading);
  const isRemoved = value => String(value || '').startsWith(removedPrefix);

  function status(text) {
    if (!editable) return;
    $('msg').textContent = text;
    $('cameraMsg').textContent = text;
  }
  function classStatus(text) { if (editable) { $('classificationMsg').textContent=text; $('selectionFeedback').textContent=text; } }

  function group(category) {
    if (groups.has(category)) return groups.get(category);
    const wrapper = document.createElement('div');
    wrapper.className = 'photo-group';
    wrapper.dataset.group = category;
    const h = document.createElement('h3');
    h.textContent = categoryLabel(category);
    const total = document.createElement('span');
    h.append(total);
    const grid = document.createElement('div');
    grid.className = 'photo-grid';
    wrapper.append(h, grid);
    gallery.append(wrapper);
    const result = {wrapper, grid, total};
    groups.set(category, result);
    return result;
  }
  function groupGallery() {
    if(workspace){
      const ordered=allCards().sort((a,b)=>Number(a.dataset.order)-Number(b.dataset.order));
      ordered.forEach((card,i)=>{
        if(gallery.children[i]!==card)gallery.insertBefore(card,gallery.children[i]||null);
        card.hidden=!!activeFilter()&&card.dataset.cat!==activeFilter();
      });
      return;
    }
    gallery.classList.add('grouped');
    const order = [...$('filter').options].map(option => option.value).filter(Boolean);
    const items = allCards().sort((a,b) => Number(a.dataset.order)-Number(b.dataset.order));
    for (const card of items) {
      if (!groups.has(card.dataset.cat) || card.parentElement !== groups.get(card.dataset.cat).grid) {
        group(card.dataset.cat).grid.append(card);
      }
    }
    const catOrder = cat => order.includes(cat) ? order.indexOf(cat) : order.length;
    const entries = [...groups.entries()].sort((a,b) => catOrder(a[0])-catOrder(b[0]));
    for (const [category,g] of entries) {
      gallery.append(g.wrapper);
      const ordered=[...g.grid.querySelectorAll('.photo-entry')].sort((a,b)=>Number(a.dataset.order)-Number(b.dataset.order));
      ordered.forEach((card,index)=>{if(g.grid.children[index]!==card)g.grid.insertBefore(card,g.grid.children[index]||null);});
      const n=ordered.length;
      g.total.textContent = n + (n===1?' photo':' photos');
      g.wrapper.hidden = n===0 || (!!activeFilter() && activeFilter()!==category);
    }
    items.forEach(card => { card.hidden = !!activeFilter() && card.dataset.cat !== activeFilter(); });
  }
  function setFilter(category, reset=true) {
    if (reset) selected.clear();
    $('filter').value = category;
    filter();
  }
  function filter() {
    groupGallery();
    const groupCounts = counts();
    const total = allCards().length;
    $('count').textContent = cards().length;
    for (const button of $('filterTabs').querySelectorAll('[data-filter]')) {
      const value = button.dataset.filter;
      const n = value ? (groupCounts[value] || 0) : total;
      button.querySelector('[data-count]').textContent = n;
      button.hidden = !!value && !n && value !== activeFilter();
      button.classList.toggle('active', value===activeFilter());
      button.setAttribute('aria-pressed', String(value===activeFilter()));
    }
    const visible = allCards().filter(card => !card.hidden);
    $('emptyGallery').hidden = !!visible.length;
    if (!visible.length && total) $('emptyGallery').querySelector('p').textContent = 'Aucune photo dans cette catégorie.';
    else if (!total) $('emptyGallery').querySelector('p').textContent = editable ? 'Aucune photographie. Ouvrez la caméra ou importez des images.' : 'Aucune photographie dans ce constat.';
    if (!editable && $('pdfCategory')) {
      $('pdfCategory').hidden = !activeFilter() || !visible.length;
      $('pdfCategory').href = root + '/pdf?categorie=' + encodeURIComponent(activeFilter());
    }
    if (editable) updateControls();
  }

  // Commandes de la vue Gestion des constats uniquement.
  const workspace = $('ctWorkspace');
  function quickCategory(card) {
    let select=card.querySelector('.ct-category');
    if(!select){
      select=document.createElement('select');
      select.className='ct-category';
      select.setAttribute('aria-label','Catégorie de la photo '+card.dataset.order);
      for(const b of $('classifyCategories').querySelectorAll('[data-cat]')){
        const value=b.dataset.cat;
        select.add(new Option(categoryLabel(value),value));
      }
      select.addEventListener('change',()=>{
        const value=select.value;
        select.value=card.dataset.cat;
        if(!value||value===card.dataset.cat||mutating)return;
        if(card.dataset.annotated==='1'&&card.dataset.cat==='Anomalies'){
          classStatus('Effacez les annotations avant de changer la catégorie.');return;
        }
        void mutate('classify',[card],value);
      });
      card.querySelector('.photo-tile').after(select);
    }
    if(![...select.options].some(o=>o.value===card.dataset.cat)){
      const opt=new Option(categoryLabel(card.dataset.cat),card.dataset.cat);
      opt.disabled=true;select.add(opt);
    }
    select.value=card.dataset.cat;
    select.disabled=mutating;
  }
  function updateControls() {
    const waiting = pendingCards().length;
    const saved = cards().length, sending = pendingUploads();
    const total = saved + sending + failed.length;
    $('pendingCount').textContent = waiting;
    $('pendingBadge').hidden = !waiting;
    $('count').textContent = saved;
    $('selectionCount').textContent = selected.size + (selected.size===1?' photo sélectionnée':' photos sélectionnées');
    $('selectAll').disabled = mutating || !cards().some(card => !card.hidden);
    $('selectAll').textContent = activeFilter() ? 'Sélectionner cette catégorie' : 'Tout sélectionner';
    $('clearSelection').disabled = mutating;
    $('discardSelected').disabled = mutating || !selected.size;
    $('classifyCategories').querySelectorAll('[data-cat]').forEach(button => {button.disabled = mutating || !selected.size;});
    for (const card of cards()) {
      if(workspace)quickCategory(card);
      const chosen = selected.has(card.dataset.id);
      card.classList.toggle('is-selected', chosen);
      card.querySelector('.photo-view').setAttribute('aria-pressed',String(chosen));
    }
    $('normalDock').hidden = !!selected.size;
    $('selectionDock').hidden = !selected.size;
    document.body.classList.toggle('constat-selection',!!selected.size);
    const queueText = [
      sending ? sending+' envoi(s) en cours' : '',
      failed.length ? failed.length+' envoi(s) échoué(s)' : ''
    ].filter(Boolean).join(' · ');
    $('cameraQueue').textContent = queueText;
    $('galleryQueue').textContent = queueText;
    for (const id of ['retryUploads','retryGallery']) {
      $(id).hidden = !failed.length;
      $(id).disabled = uploading;
    }
    $('dockTitle').textContent = saved+' photo(s) enregistrée(s)'+(total>saved?' / '+total+' prises':'');
    const blocked = opening || !!stream || taking || !!preview || sending || failed.length || mutating || waiting || !saved;
    $('finishBtn').disabled = !!blocked;
    if(workspace){
      $('ctTotal').textContent=saved;
      $('ctIssues').textContent=cards().filter(c=>c.dataset.cat==='Anomalies').length;
    }
    $('finishSummary').textContent = saved+' photo(s) enregistrée(s) · '+cards().filter(c=>c.dataset.cat==='Anomalies').length+' anomalie(s)';
    const button = $('dockAction');
    button.disabled = false;
    button.classList.remove('green');
    let hint = '';
    if (failed.length) { dockMode='retry';button.textContent='Réessayer les envois';button.disabled=uploading;hint='Ne quittez pas la page : '+failed.length+' photo(s) à renvoyer.'; }
    else if (waiting) { dockMode='classify';button.textContent='Classer les photos';hint=waiting+' photo(s) à classer.'; }
    else if (sending || mutating || opening || taking) { dockMode='wait';button.textContent='Enregistrement…';button.disabled=true;hint='Les opérations en cours doivent se terminer.'; }
    else if (!saved) { dockMode='capture';button.textContent='Prendre des photos';hint='Prenez au moins une photo.'; }
    else { dockMode='finish';button.textContent='Terminer le constat';button.classList.add('green');hint='Toutes les photos sont enregistrées et classées.'; }
    $('finishHint').textContent = hint;
    $('stepCapture').classList.toggle('active', !saved || !!stream || opening);
    $('stepCapture').classList.toggle('done', !!saved && !stream && !opening);
    $('stepClassify').classList.toggle('active', !!waiting && !stream);
    $('stepClassify').classList.toggle('done', !!saved && !waiting && !sending && !failed.length);
    $('stepFinish').classList.toggle('active', !blocked);
    $('camera').disabled = opening;
    $('native').disabled = opening || !!stream;
    $('import').disabled = opening || !!stream;
    $('stop').disabled = taking;
    $('snap').disabled = taking || !stream || !$('video').videoWidth || $('video').readyState < 2 || !!preview;
    $('discardedCount').textContent = $('discardedList').querySelectorAll('.discarded-photo').length;
    $('discardedPanel').hidden = !$('discardedList').querySelectorAll('.discarded-photo').length;
    $('discardedList').querySelectorAll('.restore-photo').forEach(button=>button.disabled=mutating);
  }

  function annotationActions(card,annotated=false) {
    if (card.querySelector('.annotation-actions')) return;
    const actions = document.createElement('div');actions.className='annotation-actions';
    const btn = document.createElement('button');btn.type='button';btn.className='annotate';btn.textContent=annotated?'✎ Modifier les annotations':'✎ Annoter';
    const orig = document.createElement('a');orig.className='original-link';orig.href=path(card.dataset.id)+'/original';orig.target='_blank';orig.rel='noopener';orig.textContent='Voir l’original';orig.hidden=!annotated;
    actions.append(btn,orig);card.append(actions);
  }
  function photoCard(id,category,order,annotated=false) {
    const card=document.createElement('article');
    card.className='photo-entry';card.dataset.id=id;card.dataset.cat=category;card.dataset.order=order;card.dataset.annotated=annotated?'1':'0';
    const tile=document.createElement('div');tile.className='photo-tile';
    const a=document.createElement('a');a.className='photo-view';a.href=path(id)+'/'+(annotated?'annotated':'original');a.target='_blank';a.rel='noopener';
    if(editable){a.setAttribute('role','button');a.setAttribute('aria-pressed','false');a.setAttribute('aria-label','Sélectionner la photo '+order);}
    const im=document.createElement('img');im.loading='lazy';im.src=path(id)+'/thumb';im.alt='Photo '+order+' — '+categoryLabel(category);
    a.append(im);
    if(editable){const check=document.createElement('span');check.className='photo-check';check.setAttribute('aria-hidden','true');check.textContent='✓';a.append(check);}
    const label=document.createElement('small');label.textContent=categoryLabel(category)+(annotated?' · Annotée':'');a.append(label);tile.append(a);
    const n=document.createElement('span');n.className='photo-number';n.textContent=String(order).padStart(2,'0');tile.append(n);
    if(editable){const zoom=document.createElement('button');zoom.type='button';zoom.className='zoom-photo';zoom.setAttribute('aria-label','Agrandir la photo '+order);zoom.title='Agrandir';zoom.innerHTML='<svg viewBox="0 0 24 24" width="19" height="19" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true"><circle cx="10.5" cy="10.5" r="6.5"/><path d="m16 16 5 5M10.5 7v7M7 10.5h7"/></svg>';tile.append(zoom);}
    card.append(tile);
    if(category==='Anomalies')annotationActions(card,annotated);
    return card;
  }
  function setCategory(card,category) {
    if (category===card.dataset.cat) return;
    selected.delete(card.dataset.id);
    card.dataset.cat=category;
    const annotated=category==='Anomalies' && card.dataset.annotated==='1';
    if(category!=='Anomalies')card.dataset.annotated='0';
    const view=card.querySelector('.photo-view');
    view.href=path(card.dataset.id)+'/'+(annotated?'annotated':'original');
    view.querySelector('small').textContent=categoryLabel(category)+(annotated?' · Annotée':'');
    view.querySelector('img').alt='Photo '+card.dataset.order+' — '+categoryLabel(category);
    if(category==='Anomalies')annotationActions(card,annotated);
    else card.querySelector('.annotation-actions')?.remove();
  }
  function add(id,category,order,annotated=false) {
    if(isRemoved(category))return;
    const existing = cards().find(c=>c.dataset.id===id);
    if(existing)setCategory(existing,category);
    else gallery.append(photoCard(id,category,order || ++lastOrder,annotated));
  }
  function archiveCard(card,category) {
    selected.delete(card.dataset.id);
    const entry=document.createElement('article');entry.className='discarded-photo';
    entry.dataset.id=card.dataset.id;entry.dataset.cat=category;entry.dataset.order=card.dataset.order;entry.dataset.annotated=card.dataset.annotated;
    const image=document.createElement('img');image.loading='lazy';image.src=path(card.dataset.id)+'/thumb';image.alt='Photo écartée '+card.dataset.order;
    const text=document.createElement('div'),strong=document.createElement('strong'),p=document.createElement('p');strong.textContent='Photo '+String(card.dataset.order).padStart(2,'0');p.className='muted';p.textContent=categoryLabel(category.slice(removedPrefix.length));text.append(strong,p);
    const b=document.createElement('button');b.type='button';b.className='quiet restore-photo';b.textContent='Restaurer';
    entry.append(image,text,b);$('discardedList').append(entry);card.remove();
  }
  function localCard(task) {
    const card=document.createElement('article');card.className='photo-entry local-photo';card.dataset.local='1';card.dataset.cat=pending;card.dataset.order=task.order;
    const tile=document.createElement('div');tile.className='photo-tile';
    const view=document.createElement('div');view.className='photo-view';
    const im=document.createElement('img');im.src=task.url;im.alt='Photo en attente d’envoi';const label=document.createElement('small');label.textContent='En attente d’envoi';view.append(im,label);
    const n=document.createElement('span');n.className='photo-number';n.textContent=String(task.order).padStart(2,'0');
    tile.append(view,n);card.append(tile);gallery.append(card);task.card=card;
  }

  async function responseJSON(response) {
    const result=await response.json().catch(()=>({}));
    if(!response.ok)throw new Error(result.error||'Échec HTTP '+response.status);
    return result;
  }
  async function drain() {
    if(uploading)return;
    while(queue.length) {
      uploading=true;const task=queue.shift();
      task.card.classList.remove('failed');task.card.querySelector('small').textContent='Envoi en cours…';filter();
      try {
        const data=new FormData();data.append('photo',task.blob,task.blob.name||'capture.jpg');data.append('category',pending);
        if(task.id)data.append('photo_id',task.id);
        const j=await responseJSON(await fetch(root+'/photo',{method:'POST',headers:{'X-Constats-CSRF':token},body:data}));
        if(!j.ok||!j.id)throw Error(j.error||'Enregistrement non confirmé.');
        task.card.remove();URL.revokeObjectURL(task.url);
        add(j.id,j.category||pending,task.order);
      } catch(error) {
        failed.push(task);task.card.classList.add('failed');task.card.querySelector('small').textContent='Échec — réessayer';
        status('Photo '+task.order+' non enregistrée : '+error.message+'\nRéessayez avant de quitter cette page.');
      } finally {uploading=false;filter();}
    }
    if(!failed.length)status('');
  }
  function enqueue(files) {
    for(const blob of files){
      const task={blob,id:globalThis.crypto?.randomUUID?.()||null,order:++lastOrder,url:URL.createObjectURL(blob)};
      localCard(task);queue.push(task);
    }
    filter();void drain();
  }
  function retryUploads() {
    if(uploading)return;
    queue.push(...failed.splice(0));status('');filter();void drain();
  }

  async function mutate(action,items,category) {
    if(!items.length||mutating)return;
    mutating=true;updateControls();classStatus('Enregistrement en cours…');
    let completed=0;
    try {
      for(let start=0;start<items.length;start+=200){
        const batch=items.slice(start,start+200);
        const ids=batch.map(card=>card.dataset.id);
        const expected=Object.fromEntries(batch.map(card=>[card.dataset.id,card.dataset.cat]));
        const payload={ids,expected};if(category!==undefined)payload.category=category;
        const j=await responseJSON(await fetch(root+'/photos/'+action,{method:'POST',headers:{'Content-Type':'application/json','X-Constats-CSRF':token},body:JSON.stringify(payload)}));
        for(const card of batch){
          const value=j.categories?.[card.dataset.id];
          if(!value)continue;
          if(action==='restore' && !isRemoved(value)){
            add(card.dataset.id,value,Number(card.dataset.order),card.dataset.annotated==='1'&&value==='Anomalies');card.remove();completed++;
          }else if(action==='discard' && isRemoved(value)){
            archiveCard(card,value);completed++;
          }else if(action==='classify' && !isRemoved(value)){
            setCategory(card,value);if(value===category){selected.delete(card.dataset.id);completed++;}
          }
        }
        if(!j.ok)throw Error('Certaines photos ont été modifiées ailleurs. Actualisez le constat.');
      }
      classStatus(action==='discard'?completed+' photo(s) écartée(s). Vous pouvez les restaurer ci-dessous.':action==='restore'?completed+' photo(s) restaurée(s).':completed+' photo(s) classée(s) : '+categoryLabel(category)+'.');
    }catch(error){classStatus((completed?completed+' photo(s) traitée(s). ':'')+error.message);}
    finally{
      mutating=false; $('otherTypes').open=false;
      if(activeFilter()&&!allCards().some(c=>c.dataset.cat===activeFilter()))$('filter').value='';
      filter();
    }
  }

  function releaseCamera() {
    if(stream)stream.getTracks().forEach(track=>track.stop());
    stream=null;$('video').srcObject=null;
  }
  function clearPreview(){
    if(previewURL)URL.revokeObjectURL(previewURL);
    preview=null;previewURL='';$('preview').removeAttribute('src');$('preview').hidden=true;
    $('snap').hidden=false;$('retake').hidden=$('acceptPhoto').hidden=true;
  }
  function closeCamera(scroll=true){
    if(taking)return;
    if(preview&&scroll&&!confirm('Quitter sans valider la photo affichée ?'))return;
    cameraGeneration++;opening=false;clearPreview();releaseCamera();
    if($('cameraPanel').open)$('cameraPanel').close();
    if(scroll){setFilter(pendingCards().length||pendingUploads()||failed.length?pending:'');$('photosSection').scrollIntoView({behavior:'smooth',block:'start'});}
    else filter();
  }
  async function openCamera(){
    if(opening||stream)return;
    selected.clear();opening=true;const seq=++cameraGeneration;sessionCount=0;$('sessionCount').textContent='Ouverture de la caméra…';status('');updateControls();
    $('cameraPanel').showModal();
    try{
      const opened=await navigator.mediaDevices.getUserMedia({video:{facingMode:{ideal:'environment'},width:{ideal:4096},height:{ideal:3072}},audio:false});
      if(seq!==cameraGeneration){opened.getTracks().forEach(track=>track.stop());return;}
      stream=opened;$('video').srcObject=stream;$('sessionCount').textContent='0 photo validée';await $('video').play();
    }catch(error){
      if(seq!==cameraGeneration)return;
      closeCamera(false);status('Caméra indisponible : utilisez « Appareil natif ».');
    }finally{if(seq===cameraGeneration){opening=false;updateControls();}}
  }
  function toggleSelection(card) {
    if(!editable||mutating||!card||card.dataset.local)return;
    if(selected.has(card.dataset.id))selected.delete(card.dataset.id);else selected.add(card.dataset.id);
    $('selectionFeedback').textContent='';updateControls();
  }

  // Consultation intégrée : les photos originales restent accessibles,
  // sans ouvrir un onglet à chaque agrandissement.
  function showViewer(index){
    if(index<0||index>=viewerCards.length)return;
    viewerIndex=index;const card=viewerCards[index];showOriginal=false;
    const annotated=card.dataset.annotated==='1'||!!card.querySelector('.original-link:not([hidden])');
    $('viewerStage').classList.remove('zoom');$('viewerStage').scrollTo(0,0);
    $('viewerZoom').textContent='Zoom 1:1';
    $('viewerCaption').textContent=(index+1)+' / '+viewerCards.length+' · '+categoryLabel(card.dataset.cat);
    $('viewerImage').src=card.querySelector('.photo-view').href;
    $('viewerVariant').hidden=!annotated;$('viewerVariant').textContent='Voir l’original';
    $('viewerPrev').disabled=index===0;$('viewerNext').disabled=index===viewerCards.length-1;
    if(!$('photoViewer').open)$('photoViewer').showModal();
  }
  function openViewer(card){
    viewerCards=cards().filter(c=>!c.hidden);
    showViewer(viewerCards.indexOf(card));
  }
  $('viewerClose').addEventListener('click',()=>$('photoViewer').close());
  $('photoViewer').addEventListener('close',()=>$('viewerImage').removeAttribute('src'));
  $('viewerPrev').addEventListener('click',()=>showViewer(viewerIndex-1));
  $('viewerNext').addEventListener('click',()=>showViewer(viewerIndex+1));
  $('viewerVariant').addEventListener('click',()=>{
    const card=viewerCards[viewerIndex];if(!card)return;
    showOriginal=!showOriginal;$('viewerImage').src=showOriginal?path(card.dataset.id)+'/original':card.querySelector('.photo-view').href;
    $('viewerVariant').textContent=showOriginal?'Voir la photo annotée':'Voir l’original';
    $('viewerStage').classList.remove('zoom');$('viewerZoom').textContent='Zoom 1:1';$('viewerStage').scrollTo(0,0);
  });
  $('viewerZoom').addEventListener('click',()=>{
    const zoom=$('viewerStage').classList.toggle('zoom');$('viewerZoom').textContent=zoom?'Vue entière':'Zoom 1:1';
  });
  $('photoViewer').addEventListener('keydown',e=>{if(e.key==='ArrowLeft')showViewer(viewerIndex-1);if(e.key==='ArrowRight')showViewer(viewerIndex+1);});
  let swipeStart=null;
  $('viewerStage').addEventListener('touchstart',e=>{if(e.touches.length===1&&!$('viewerStage').classList.contains('zoom'))swipeStart=e.touches[0].clientX;else swipeStart=null;},{passive:true});
  $('viewerStage').addEventListener('touchend',e=>{if(swipeStart===null)return;const distance=e.changedTouches[0].clientX-swipeStart;if(Math.abs(distance)>75)showViewer(viewerIndex+(distance<0?1:-1));swipeStart=null;},{passive:true});
  $('filterTabs').addEventListener('click',e=>{const b=e.target.closest('[data-filter]');if(b)setFilter(b.dataset.filter);});
  $('filter').addEventListener('change',()=>{selected.clear();filter();});
  gallery.addEventListener('click',e=>{
    const zoom=e.target.closest('.zoom-photo'),view=e.target.closest('.photo-view'),original=e.target.closest('.original-link');
    if(zoom){e.preventDefault();openViewer(zoom.closest('.photo-entry'));return;}
    if(original){
      e.preventDefault();const card=original.closest('.photo-entry');openViewer(card);
      if(!$('viewerVariant').hidden)$('viewerVariant').click();
      return;
    }
    if(!view||view.tagName!=='A')return;
    const card=view.closest('.photo-entry');if(!card||card.dataset.local)return;
    e.preventDefault();
    if(editable)toggleSelection(card);else openViewer(card);
  });
  gallery.addEventListener('keydown',e=>{if(editable&&e.key===' '&&e.target.classList.contains('photo-view')){e.preventDefault();toggleSelection(e.target.closest('.photo-entry'));}});
  if(!editable){filter();return;}

  if(workspace){
    const steps=[$('stepCapture'),$('stepClassify'),$('stepFinish')];
    steps.forEach((b,i)=>{
      b.tabIndex=0;b.setAttribute('role','button');
      b.addEventListener('keydown',e=>{if(['Enter',' '].includes(e.key)){e.preventDefault();b.click()}});
      b.addEventListener('click',()=>{
        if(i===2&&!$('finishBtn').disabled){$('finishPanel').showModal();return}
        if(i===2)classStatus($('finishHint').textContent);
        const capture=i===0||!allCards().length;
        if(!capture&&i===2&&pendingCards().length)setFilter(pending);
        $(capture?'captureSection':'photosSection').scrollIntoView({block:'start'});
      });
    });
    $('captureSection').addEventListener('dragover',e=>e.preventDefault());
    $('captureSection').addEventListener('drop',e=>{
      e.preventDefault();
      const files=[...e.dataTransfer.files].filter(f=>f.type.startsWith('image/'));
      if(files.length){enqueue(files);setFilter(pending);}
    });
  }
  $('camera').addEventListener('click',openCamera);
  $('retryUploads').addEventListener('click',retryUploads);$('retryGallery').addEventListener('click',retryUploads);
  $('video').addEventListener('loadedmetadata',updateControls);$('video').addEventListener('playing',updateControls);
  $('snap').addEventListener('click',()=>{
    const v=$('video');if(!stream||!v.videoWidth||v.readyState<2||taking||preview)return;
    taking=true;updateControls();
    try{
      const canvas=document.createElement('canvas');canvas.width=v.videoWidth;canvas.height=v.videoHeight;
      canvas.getContext('2d').drawImage(v,0,0);
      canvas.toBlob(blob=>{
        taking=false;
        if(blob&&stream){preview=blob;previewURL=URL.createObjectURL(blob);$('preview').src=previewURL;$('preview').hidden=false;$('snap').hidden=true;$('retake').hidden=$('acceptPhoto').hidden=false;}
        else status('Photo non capturée. Réessayez.');
        updateControls();
      },'image/jpeg',.97);
    }catch(error){taking=false;status('Photo non capturée. Réessayez.');updateControls();}
  });
  $('retake').addEventListener('click',()=>{clearPreview();updateControls();});
  $('acceptPhoto').addEventListener('click',()=>{
    if(!preview)return;const blob=preview;clearPreview();sessionCount++;
    $('sessionCount').textContent=sessionCount+(sessionCount===1?' photo validée':' photos validées');enqueue([blob]);
  });
  $('stop').addEventListener('click',()=>closeCamera());
  $('cameraPanel').addEventListener('cancel',e=>{e.preventDefault();closeCamera();});
  $('native').addEventListener('click',()=>$('capture').click());
  $('import').addEventListener('click',()=>$('file').click());
  for(const id of ['capture','file'])$(id).addEventListener('change',event=>{
    const files=[...event.target.files];event.target.value='';if(!files.length)return;
    enqueue(files);setFilter(pending);$('photosSection').scrollIntoView({behavior:'smooth',block:'start'});
  });
  $('selectAll').addEventListener('click',()=>{if(!mutating){for(const card of cards())if(!card.hidden)selected.add(card.dataset.id);updateControls();}});
  $('clearSelection').addEventListener('click',()=>{selected.clear();updateControls();});
  $('classifyCategories').addEventListener('click',event=>{
    const button=event.target.closest('[data-cat]');if(!button||mutating||!selected.size)return;
    const items=cards().filter(c=>selected.has(c.dataset.id));
    if(button.dataset.cat!=='Anomalies'&&items.some(c=>c.dataset.cat==='Anomalies'&&c.dataset.annotated==='1')){
      classStatus('Une anomalie annotée ne peut pas changer de type. Effacez d’abord ses annotations.');return;
    }
    void mutate('classify',items,button.dataset.cat);
  });
  $('discardSelected').addEventListener('click',()=>{
    if(mutating||!selected.size)return;
    if(confirm('Écarter '+selected.size+' photo(s) de ce constat ? Vous pourrez les restaurer avant la validation.'))void mutate('discard',cards().filter(c=>selected.has(c.dataset.id)));
  });
  $('discardedList').addEventListener('click',e=>{
    const b=e.target.closest('.restore-photo');if(b&&!mutating)void mutate('restore',[b.closest('.discarded-photo')]);
  });
  $('dockAction').addEventListener('click',()=>{
    if(dockMode==='capture')void openCamera();
    else if(dockMode==='retry')retryUploads();
    else if(dockMode==='classify'){setFilter(pending);$('photosSection').scrollIntoView({behavior:'smooth',block:'start'});}
    else if(dockMode==='finish'&&!$('finishBtn').disabled)$('finishPanel').showModal();
  });
  $('closeFinish').addEventListener('click',()=>$('finishPanel').close());
  $('finish').addEventListener('submit',e=>{updateControls();if($('finishBtn').disabled)e.preventDefault();});
  window.addEventListener('pagehide',()=>{
    if(stream||opening){cameraGeneration++;opening=false;releaseCamera();clearPreview();if($('cameraPanel').open)$('cameraPanel').close();}
  });
  window.addEventListener('beforeunload',event=>{
    if(pendingUploads()||failed.length||preview||taking||mutating){event.preventDefault();event.returnValue='';}
  });
  filter();
})();
