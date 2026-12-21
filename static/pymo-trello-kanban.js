/* One set of server-rendered cards, one existing protected status form.
   No client-side database mutation or Trello API call. */
(() => {
  'use strict';
  const list = document.getElementById('tw-list');
  const board = document.getElementById('tw-board');
  const toggle = document.getElementById('tw-view-switch');
  if (!list || !board || !toggle) return;
  const cards = [...list.querySelectorAll('[data-tw-search]')];
  const columns = [...board.querySelectorAll('[data-tw-column]')];
  const query = document.getElementById('tw-query');
  const noMatch = document.getElementById('tw-no-match');
  const listEmpty = document.getElementById('tw-list-empty');
  const tabs = document.querySelector('.tw-tabs');
  const hint = document.getElementById('tw-board-hint');
  const status = document.getElementById('tw-drag-status');
  const dialog = document.getElementById('tw-card-dialog');
  const dialogBody = dialog.querySelector('.tw-dialog-body');
  const closeButton = dialog.querySelector('.tw-dialog-close');
  let opened = null;
  function openCard(card, trigger) {
    if (submitted || drag || opened) return;
    if (typeof dialog.showModal !== 'function') { setMode('list', true); return; }
    const placeholder = document.createElement('div');
    placeholder.className = 'tw-card-placeholder';
    placeholder.style.height = card.getBoundingClientRect().height + 'px';
    card.before(placeholder);
    const details = card.querySelector('.tw-details');
    opened = {card, trigger, placeholder, details, wasOpen: details.open};
    dialogBody.append(card);
    details.open = true;
    dialog.showModal();
  }
  closeButton.addEventListener('click', () => dialog.close());
  dialog.addEventListener('close', () => {
    if (!opened) return;
    const {card, trigger, placeholder, details, wasOpen} = opened;
    opened = null;
    details.open = wasOpen;
    placeholder.replaceWith(card);
    if (!preference && mode !== (media.matches ? 'board' : 'list')) setMode(media.matches ? 'board' : 'list');
    else trigger.focus({preventScroll:true});
  });
  board.addEventListener('click', e => {
    const trigger = e.target.closest('.tw-card-preview');
    if (trigger) openCard(trigger.closest('[data-tw-status]'), trigger);
  });
  const media = matchMedia('(orientation: landscape) and (min-width: 760px)');
  const key = 'esi-pymo-demandes-view-v1';
  
  const sourceColumns = {
    'etiquettes a changer': 'etiquettes',
    'depart enlevement client fournisseur dhl': 'depart',
    'avis d arrivee': 'arrivee'
  };
  const normalize = s => (s || '').normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLowerCase().replace(/[^a-z0-9]+/g, ' ').trim();
  const group = card => card.dataset.twKey || (card.dataset.twStatus === 'a_faire'
    ? (sourceColumns[normalize(card.dataset.twSource)] || 'a_faire')
    : card.dataset.twStatus);
  let preference = null, mode = 'list', drag = null, submitted = false;
  try { preference = localStorage.getItem(key); } catch (_) {}
  if (!['list', 'board'].includes(preference)) preference = null;

  function filter() {
    const term = normalize(query.value);
    let shown = 0, eligible = 0;
    for (const card of cards) {
      const inView = mode === 'board' || card.dataset.twStatus === list.dataset.twTab;
      if (inView) eligible++;
      card.hidden = !inView || !normalize(card.dataset.twSearch).includes(term);
      if (!card.hidden) shown++;
    }
    noMatch.hidden = !term || !eligible || shown > 0;
    if (listEmpty) listEmpty.hidden = mode === 'board';
    for (const col of columns) {
      const all = [...col.querySelectorAll('[data-tw-search]')];
      const visible = all.filter(c => !c.hidden).length;
      const total = Number(col.dataset.twTotal) || all.length;
      col.querySelector('[data-tw-count]').textContent = term ? visible + '/' + total : total;
      const empty = col.querySelector('.tw-column-empty');
      empty.hidden = visible > 0;
      empty.textContent = term && all.length ? 'Aucun résultat' : 'Aucune demande';
    }
  }
  function setMode(value, persist = false) {
    if (drag) finish();
    mode = value;
    if (persist) { preference = value; try { localStorage.setItem(key, value); } catch (_) {} }
    for (const card of cards) {
      if (mode === 'board') {
        const col = columns.find(c => c.dataset.twColumn === group(card));
        (col || columns[0]).querySelector('.tw-column-cards').append(card);
      } else list.insertBefore(card, listEmpty || null);
    }
    board.hidden = mode !== 'board';
    list.hidden = tabs.hidden = mode === 'board';
    hint.hidden = mode !== 'board';
    const historyList=document.getElementById('tw-list-history');if(historyList)historyList.hidden=mode==='board';
    toggle.querySelectorAll('button').forEach(b => b.setAttribute('aria-pressed', String(b.dataset.twView === mode)));
    filter();
  }
  toggle.hidden = false;
  toggle.addEventListener('click', e => {
    const b = e.target.closest('[data-tw-view]');
    if (b && !submitted) setMode(b.dataset.twView, true);
  });
  media.addEventListener('change', () => { if (!preference && !submitted && !opened) setMode(media.matches ? 'board' : 'list'); });
  query.addEventListener('input', filter);

  // The ordinary buttons and the drop both submit the SAME form, carrying the
  // server-issued revision, CSRF token and expected status. No optimistic move.
  document.querySelectorAll('.tw-work form').forEach(form => form.addEventListener('submit', e => {
    if (form.hasAttribute('data-tw-import')) return;
    if (submitted) { e.preventDefault(); return; }
    if (form.hasAttribute('data-tw-use-trello') && !confirm('Reprendre le statut actuel de Trello et abandonner le déplacement ESI non synchronisé ?')){e.preventDefault();return;}
    if (form.elements.target_column?.value === 'termine' && !confirm('Confirmer que cette demande est terminée ? Cela ne valide aucun mouvement de stock.')) {
      e.preventDefault(); return;
    }
    submitted = true;
    const button = form.querySelector('button[type=submit]');
    if (button) { button.disabled = true; button.textContent = 'Enregistrement…'; }
  }));
  const importForm=document.querySelector('[data-tw-import]');
  if(importForm)importForm.addEventListener('submit',async e=>{
    e.preventDefault();
    if(submitted)return;
    submitted=true;
    const b=importForm.querySelector('button'),progress=document.getElementById('tw-import-progress');
    b.disabled=true;progress.hidden=false;
    let before='',scanned=0,imported=0;
    try{
      for(let page=0;page<500;page++){
        const form=new FormData(importForm);form.set('paged','1');form.set('before',before);
        progress.textContent='Synchronisation Trello… '+scanned+' cartes lues.';
        const r=await fetch(importForm.action,{method:'POST',body:form,cache:'no-store'});
        const data=await r.json();
        if(!r.ok||!data.ok)throw Error(data.error||'Synchronisation interrompue.');
        scanned+=Number(data.scanned)||0;imported+=Number(data.imported)||0;
        if(!data.cursor){progress.textContent=scanned+' cartes lues · '+imported+' traitées. Actualisation…';location.reload();return;}
        if(before===data.cursor)throw Error('Curseur inchangé.');
        before=data.cursor;
      }
      throw Error('Limite de pages atteinte.');
    }catch(err){
      progress.textContent=scanned+' cartes lues avant interruption : '+err.message+' Relancez la synchronisation (sans doublons).';
      b.disabled=false;submitted=false;
    }
  });
  function highlight(x, y) {
    const target = document.elementFromPoint(x, y)?.closest('[data-tw-column]');
    columns.forEach(c => c.classList.toggle('tw-drop-hover', c === target && c.dataset.twColumn !== drag.source));
    return target;
  }
  function animate() {
    if (!drag || !drag.active) return;
    const r = board.getBoundingClientRect();
    const edge = 56;
    if (drag.y >= r.top && drag.y <= r.bottom) {
      if (drag.x < r.left + edge && drag.x >= r.left - 20) board.scrollLeft -= 15;
      if (drag.x > r.right - edge && drag.x <= r.right + 20) board.scrollLeft += 15;
    }
    highlight(drag.x, drag.y);
    drag.frame = requestAnimationFrame(animate);
  }
  function finish() {
    if (!drag) return;
    const old = drag; drag = null;
    cancelAnimationFrame(old.frame);
    if (old.handle.hasPointerCapture(old.id)) old.handle.releasePointerCapture(old.id);
    old.ghost?.remove();
    old.card.classList.remove('tw-dragging');
    columns.forEach(c => c.classList.remove('tw-drop-allowed', 'tw-drop-hover'));
    status.hidden = true;
    return old;
  }
  board.addEventListener('pointerdown', e => {
    const handle = e.target.closest('.tw-grip');
    if (!handle || !e.isPrimary || e.button !== 0 || submitted || drag) return;
    const card = handle.closest('[data-tw-status]');
    const form = card.querySelector('form[data-tw-advance]');
    const source = group(card);
    if (!source || !form || form.querySelector('button').disabled) return;
    e.preventDefault();
    drag = {handle, card, form, source, id:e.pointerId, x:e.clientX, y:e.clientY, startX:e.clientX, startY:e.clientY, active:false};
    handle.setPointerCapture(e.pointerId);
  });
  board.addEventListener('pointermove', e => {
    if (!drag || e.pointerId !== drag.id) return;
    drag.x = e.clientX; drag.y = e.clientY;
    if (!drag.active && Math.hypot(drag.x-drag.startX, drag.y-drag.startY) < 8) return;
    if (!drag.active) {
      drag.active = true;
      drag.card.classList.add('tw-dragging');
      drag.ghost = document.createElement('div');
      drag.ghost.className = 'tw-drag-ghost';
      drag.ghost.textContent = drag.card.querySelector('h3').textContent;
      document.body.append(drag.ghost);
      columns.forEach(c => c.classList.toggle('tw-drop-allowed', c.dataset.twColumn !== drag.source));
      status.textContent = 'Déposez vers la colonne mise en évidence.';
      status.hidden = false;
      drag.frame = requestAnimationFrame(animate);
    }
    drag.ghost.style.transform = 'translate(' + (drag.x+12) + 'px,' + (drag.y+12) + 'px)';
    highlight(drag.x, drag.y);
  });
  board.addEventListener('pointerup', e => {
    if (!drag || e.pointerId !== drag.id) return;
    const target = drag.active ? highlight(e.clientX, e.clientY) : null;
    const old = finish();
    if (target?.dataset.twColumn && target.dataset.twColumn !== old.source && !submitted) {
      const field=old.form.elements.target_column;
      if ([...field.options].some(o=>o.value===target.dataset.twColumn)) {field.value=target.dataset.twColumn;old.form.requestSubmit();}
    }
  });
  board.addEventListener('pointercancel', e => { if (drag?.id === e.pointerId) finish(); });
  board.addEventListener('lostpointercapture', e => { if (drag?.id === e.pointerId) finish(); });
  document.addEventListener('keydown', e => { if (e.key === 'Escape' && drag) finish(); });
  window.addEventListener('blur', finish);
  setMode(preference || (media.matches ? 'board' : 'list'));
})();
