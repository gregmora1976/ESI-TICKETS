/* Capture successive, puis classement des photographies d'un constat. */
(() => {
  'use strict';
  const $ = id => document.getElementById(id);
  const config = $('constatConfig');
  const root = config.dataset.root;
  const token = config.dataset.token;
  const pending = config.dataset.pending;
  const editable = config.dataset.editable === '1';
  const gallery = $('gallery');
  const cards = () => [...gallery.querySelectorAll('.photo-entry')];
  const pendingCards = () => cards().filter(card => card.dataset.cat === pending);
  const filter = () => {
    const category = $('filter').value;
    cards().forEach(card => { card.hidden = !!category && card.dataset.cat !== category; });
    $('pdf').href = root + '/pdf' + (category ? '?categorie=' + encodeURIComponent(category) : '');
    if (editable) updateControls();
  };
  $('filter').addEventListener('change', () => { if (editable) selected.clear(); filter(); });
  if (!editable) { filter(); return; }

  let stream = null, opening = false, taking = false, preview = null, previewURL = '';
  let sessionCount = 0, uploading = false, classifying = false;
  const queue = [], failed = [];
  const selected = new Set();

  const status = text => { $('msg').textContent = text; };
  const classStatus = text => { $('classificationMsg').textContent = text; };
  const path = id => root + '/photo/' + encodeURIComponent(id);
  const pendingUploads = () => queue.length + Number(uploading);
  const visiblePending = () => pendingCards().filter(card => !card.hidden);
  function updateControls() {
    const num = pendingCards().length;
    $('count').textContent = String(cards().length);
    $('pendingCount').textContent = String(num);
    $('classifyPanel').hidden = num === 0;
    $('selectionCount').textContent = selected.size + (selected.size > 1 ? ' sélectionnées' : ' sélectionnée');
    $('selectAll').disabled = classifying || !visiblePending().length;
    $('clearSelection').disabled = classifying || !selected.size;
    $('classifyCategories').querySelectorAll('button').forEach(button => {
      button.disabled = classifying || !selected.size;
    });
    cards().forEach(card => {
      const box = card.querySelector('.photo-select');
      if (!box) return;
      box.checked = selected.has(card.dataset.id);
      box.disabled = classifying;
      card.classList.toggle('is-selected', box.checked);
    });
    const sending = pendingUploads();
    $('cameraQueue').textContent = [
      sending ? sending + ' photo(s) en cours d’enregistrement…' : '',
      failed.length ? failed.length + ' envoi(s) échoué(s) : à réessayer.' : ''
    ].filter(Boolean).join(' ');
    $('galleryQueue').textContent = $('cameraQueue').textContent;
    for (const id of ['retryUploads', 'retryGallery']) {
      $(id).hidden = !failed.length;
      $(id).disabled = uploading;
    }
    const finishHint = opening || stream ? 'Terminez la prise de photos.'
      : taking || preview ? 'Validez ou reprenez la photo.'
      : sending ? 'Attendez la fin de l’enregistrement des photos.'
      : failed.length ? 'Réessayez les envois échoués avant de terminer.'
      : classifying ? 'Classement en cours…'
      : num ? 'Classez les ' + num + ' photo(s) restantes avant de valider.'
      : !cards().length ? 'Prenez au moins une photo.' : '';
    $('finishHint').textContent = finishHint;
    $('finishBtn').disabled = !!finishHint;
    $('camera').disabled = opening;
    $('native').disabled = opening || !!stream;
    $('import').disabled = opening || !!stream;
    $('stop').disabled = taking;
    $('snap').disabled = taking || !stream || !$('video').videoWidth || $('video').readyState < 2 || !!preview;
  }

  function selectPending(card) {
    const label = document.createElement('label');
    label.className = 'select-photo';
    const box = document.createElement('input');
    box.className = 'photo-select';
    box.type = 'checkbox';
    label.append(box, document.createTextNode('Sélectionner'));
    card.append(label);
  }

  function annotationActions(card) {
    if (card.querySelector('.annotation-actions')) return;
    const actions = document.createElement('div');
    actions.className = 'annotation-actions';
    const btn = document.createElement('button');
    btn.type = 'button';
    btn.className = 'annotate';
    btn.textContent = '✎ Annoter';
    const orig = document.createElement('a');
    orig.className = 'original-link';
    orig.href = path(card.dataset.id) + '/original';
    orig.target = '_blank';
    orig.rel = 'noopener';
    orig.textContent = 'Voir l’original';
    orig.hidden = true;
    actions.append(btn, orig);
    card.append(actions);
  }

  function setCategory(card, category) {
    if (category === card.dataset.cat) return;
    selected.delete(card.dataset.id);
    card.dataset.cat = category;
    card.classList.remove('is-selected');
    card.querySelector('.select-photo')?.remove();
    card.querySelector('.photo-view small').textContent = category;
    card.querySelector('img').alt = category;
    if (category === 'Anomalies') annotationActions(card);
  }

  function add(id, category) {
    const existing = cards().find(card => card.dataset.id === id);
    if (existing) { setCategory(existing, category); filter(); return; }
    const card = document.createElement('article');
    card.className = 'photo-entry';
    card.dataset.id = id;
    card.dataset.cat = category;
    const a = document.createElement('a');
    a.className = 'photo-view';
    a.href = path(id) + '/original';
    a.target = '_blank';
    a.rel = 'noopener';
    const im = document.createElement('img');
    im.loading = 'lazy';
    im.src = path(id) + '/thumb';
    im.alt = category;
    const label = document.createElement('small');
    label.textContent = category;
    a.append(im, label);
    card.append(a);
    if (category === pending) selectPending(card);
    if (category === 'Anomalies') annotationActions(card);
    gallery.append(card);
    filter();
  }

  async function responseJSON(response) {
    const result = await response.json().catch(() => ({}));
    if (!response.ok) throw new Error(result.error || 'Échec HTTP ' + response.status);
    return result;
  }

  // Les photos validées partent en arrière-plan, sans bloquer la caméra.
  // Une photo en erreur reste dans la file de reprise jusqu'au prochain essai.
  async function drain() {
    if (uploading) return;
    while (queue.length) {
      uploading = true;
      const task = queue.shift();
      updateControls();
      try {
        const data = new FormData();
        data.append('photo', task.blob, task.blob.name || 'capture.jpg');
        data.append('category', pending);
        if (task.id) data.append('photo_id', task.id);
        const j = await responseJSON(await fetch(root + '/photo', {
          method: 'POST', headers: {'X-Constats-CSRF': token}, body: data
        }));
        if (!j.ok || !j.id) throw new Error(j.error || 'Enregistrement non confirmé.');
        add(j.id, j.category || pending);
      } catch (error) {
        failed.push(task);
        status('Une photo n’a pas été enregistrée : ' + error.message + '\nRéessayez sans quitter cette page.');
      } finally {
        uploading = false;
        updateControls();
      }
    }
    if (!failed.length) status('');
  }

  function enqueue(files) {
    for (const blob of files) queue.push({blob, id: globalThis.crypto?.randomUUID?.() || null});
    updateControls();
    void drain();
  }

  function retryUploads() {
    if (uploading) return;
    queue.push(...failed.splice(0));
    status('');
    updateControls();
    void drain();
  }
  $('retryUploads').addEventListener('click', retryUploads);
  $('retryGallery').addEventListener('click', retryUploads);

  function releaseCamera() {
    if (stream) stream.getTracks().forEach(track => track.stop());
    stream = null;
    $('video').srcObject = null;
  }

  function clearPreview() {
    if (previewURL) URL.revokeObjectURL(previewURL);
    preview = null;
    previewURL = '';
    $('preview').removeAttribute('src');
    $('preview').hidden = true;
    $('snap').hidden = false;
    $('retake').hidden = $('acceptPhoto').hidden = true;
  }

  function closeCamera(scroll = true) {
    if (taking) return;
    if (preview && scroll && !confirm('Quitter sans valider la photo affichée ?')) return;
    clearPreview();
    releaseCamera();
    $('cameraPanel').hidden = true;
    $('camera').hidden = false;
    updateControls();
    if (scroll) {
      $('filter').value = pendingCards().length || pendingUploads() ? pending : '';
      filter();
      $('photosSection').scrollIntoView({behavior: 'smooth', block: 'start'});
    }
  }

  $('camera').addEventListener('click', async () => {
    if (opening || stream) return;
    opening = true;
    updateControls();
    status('');
    try {
      stream = await navigator.mediaDevices.getUserMedia({
        video: {facingMode: {ideal: 'environment'}, width: {ideal: 4096}, height: {ideal: 3072}},
        audio: false
      });
      sessionCount = 0;
      $('sessionCount').textContent = '0 photo validée';
      $('video').srcObject = stream;
      $('cameraPanel').hidden = false;
      $('camera').hidden = true;
      await $('video').play();
    } catch (error) {
      releaseCamera();
      $('cameraPanel').hidden = true;
      $('camera').hidden = false;
      status('Caméra indisponible : utilisez « Photo avec l’appareil ».');
    } finally {
      opening = false;
      updateControls();
    }
  });

  $('video').addEventListener('loadedmetadata', updateControls);
  $('video').addEventListener('playing', updateControls);
  $('snap').addEventListener('click', () => {
    const v = $('video');
    if (!stream || !v.videoWidth || v.readyState < 2 || taking || preview) return;
    taking = true;
    updateControls();
    try {
      const canvas = document.createElement('canvas');
      canvas.width = v.videoWidth;
      canvas.height = v.videoHeight;
      canvas.getContext('2d').drawImage(v, 0, 0);
      canvas.toBlob(blob => {
        taking = false;
        if (blob && stream) {
          preview = blob;
          previewURL = URL.createObjectURL(blob);
          $('preview').src = previewURL;
          $('preview').hidden = false;
          $('snap').hidden = true;
          $('retake').hidden = $('acceptPhoto').hidden = false;
        } else status('Photo non capturée. Réessayez.');
        updateControls();
      }, 'image/jpeg', 0.97);
    } catch (error) {
      taking = false;
      status('Photo non capturée. Réessayez.');
      updateControls();
    }
  });

  $('retake').addEventListener('click', () => { clearPreview(); updateControls(); });
  $('acceptPhoto').addEventListener('click', () => {
    if (!preview) return;
    const blob = preview;
    clearPreview();
    sessionCount++;
    $('sessionCount').textContent = sessionCount + (sessionCount > 1 ? ' photos validées' : ' photo validée');
    enqueue([blob]);
  });
  $('stop').addEventListener('click', () => closeCamera());
  $('native').addEventListener('click', () => $('capture').click());
  $('import').addEventListener('click', () => $('file').click());
  for (const id of ['capture', 'file']) $(id).addEventListener('change', event => {
    const files = [...event.target.files];
    event.target.value = '';
    if (!files.length) return;
    enqueue(files);
    $('filter').value = pending;
    filter();
  });

  gallery.addEventListener('change', event => {
    if (!event.target.classList.contains('photo-select') || classifying) return;
    const card = event.target.closest('.photo-entry');
    if (card.dataset.cat !== pending) return;
    if (event.target.checked) selected.add(card.dataset.id);
    else selected.delete(card.dataset.id);
    updateControls();
  });
  $('selectAll').addEventListener('click', () => {
    for (const card of visiblePending()) selected.add(card.dataset.id);
    updateControls();
  });
  $('clearSelection').addEventListener('click', () => { selected.clear(); updateControls(); });

  $('classifyCategories').addEventListener('click', async event => {
    const button = event.target.closest('[data-cat]');
    if (!button || classifying || !selected.size) return;
    classifying = true;
    updateControls();
    classStatus('Classement en cours…');
    const ids = [...selected];
    let completed = 0;
    try {
      for (let start = 0; start < ids.length; start += 200) {
        const batch = ids.slice(start, start + 200);
        const j = await responseJSON(await fetch(root + '/photos/classify', {
          method: 'POST',
          headers: {'Content-Type': 'application/json', 'X-Constats-CSRF': token},
          body: JSON.stringify({ids: batch, category: button.dataset.cat})
        }));
        for (const card of cards()) {
          if (!batch.includes(card.dataset.id)) continue;
          const category = j.categories?.[card.dataset.id];
          if (category && category !== pending) setCategory(card, category);
          if (category === button.dataset.cat) completed++;
        }
        if (!j.ok) throw new Error('Certaines photos n’ont pas pu être classées. Actualisez le constat.');
      }
      classStatus(completed + ' photo(s) classée(s) : ' + button.textContent + '.');
    } catch (error) {
      classStatus((completed ? completed + ' photo(s) classée(s). ' : '') + error.message);
    } finally {
      classifying = false;
      if (!pendingCards().length && $('filter').value === pending) $('filter').value = '';
      filter();
    }
  });

  window.addEventListener('pagehide', () => {
    releaseCamera();
    clearPreview();
    $('cameraPanel').hidden = true;
    $('camera').hidden = false;
    updateControls();
  });
  window.addEventListener('beforeunload', event => {
    if (pendingUploads() || failed.length || preview || taking || classifying) {
      event.preventDefault();
      event.returnValue = '';
    }
  });
  $('finish').addEventListener('submit', event => {
    updateControls();
    if ($('finishBtn').disabled || !confirm('Valider définitivement ce constat ?')) event.preventDefault();
  });
  filter();
})();
