'use strict';

const $ = id => document.getElementById(id),
  v = id => $(id).value.trim(),
  esc = s => String(s ?? '').replaceAll('&', '&amp;').replaceAll('<', '&lt;').replaceAll('>', '&gt;').replaceAll('"', '&quot;');
const icons = {
  file: 'M5 3h9l5 5v13H5z M14 3v6h5 M9 13h6M9 17h6',
  folder: 'M2 5h8l2 3h10v12H2z',
  truck: 'M2 17V5h13v12H8m7-8h4l3 5v3h-1M8 17a2.5 2.5 0 1 1-5 0 2.5 2.5 0 0 1 5 0M21 17a2.5 2.5 0 1 1-5 0 2.5 2.5 0 0 1 5 0',
  upload: 'M12 16V3m-6 6 6-6 6 6M3 16v5h18v-5',
  box: 'M2 7l10-5 10 5v11l-10 5-10-5zM2 7l10 5 10-5M12 12v11M7 5l10 5'
};
function draw() {
  document.querySelectorAll('[data-i]').forEach(i => i.innerHTML = '<svg fill="none" stroke="currentColor" stroke-width="1.7" stroke-linejoin="round" stroke-linecap="round" viewBox="0 0 24 24"><path d="' + icons[i.dataset.i] + '"/></svg>');
}
function field(id, label, value = '', placeholder = '', opts = '') {
  return '<label>' + label + '<input id="' + id + '" value="' + esc(value) + '" placeholder="' + esc(placeholder) + '" ' + opts + '></label>';
}
$('transport').innerHTML = ['Expéditeur', 'Transporteur'].map((t, i) => '<div><h3>' + t + '</h3><div class="fields">' + field('name' + i, 'Nom', '', 'Raison sociale') + field('contact' + i, 'Contact', '', 'Nom ou téléphone') + '<div class="full">' + field('address' + i, 'Adresse', '', 'Adresse complète') + '</div>' + (i ? '<div class="full">' + field('refT', 'Référence transporteur', '', 'N° de lettre de voiture') + '</div>' : '') + '</div></div>').join('');
function copySender() {
  for (let k of ['name', 'contact', 'address']) $(k + 1).value = v(k + 0);
}
let rows = [],
  step = 0,
  files = [];
const dossier = r => r.d || v('dos'),
  proj = r => r.project || '',
  fmt = x => x.toLocaleString('fr-FR', {
    maximumFractionDigits: 3
  });
function totals() {
  return rows.reduce((a, r) => {
    const q = +r.q;
    a[0] += q;
    a[1] += q * (r.l || 0) * (r.w || 0) * (r.h || 0) / 1e6;
    a[2] += q * (r.l || 0) * (r.w || 0) / 1e4;
    a[3] += q * (r.p || 0);
    return a;
  }, [0, 0, 0, 0]);
}
function summary() {
  let t = totals();
  $('summary').innerHTML = [['Dossier ' + (v('dos') || '—'), v('client') || 'Client à préciser'], ['Unités prévues', t[0]], ['Volume connu', fmt(t[1]) + ' m³'], ['Surface connue', fmt(t[2]) + ' m²'], ['Poids connu', fmt(t[3]) + ' kg']].map(([k, x]) => '<div class="wraptext"><small>' + esc(k) + '</small><b>' + esc(x) + '</b></div>').join('');
}
function modal(title, html) {
  $('subject').textContent = title;
  $('body').innerHTML = html;
  if (!$('modal').open) $('modal').showModal();
  $('modal').scrollTop = 0;
}
function emptyForm() {
  if (!confirm('Effacer les saisies de cet avis ?')) return;
  ++lookupSequence;
  clearTimeout(duplicateTimer);
  ++duplicateSequence;
  $('info').reset();
  $('dos').value = '';
  $('lookup').textContent = '';
  $('transport').querySelectorAll('input').forEach(x => x.value = '');
  rows = [];
  draft = blank();
  files = [];
  expanded.clear();
  $('comment').value = '';
  docs();
  summary();
  $('dos').focus();
}
function cancelOrBack() {
  if (step) go(step - 1);else if (confirm('Quitter la création de cet avis sans enregistrer ?')) location.assign(form.dataset.return);
}
function note(title, message) {
  modal(title, '<p>' + esc(message) + '</p>');
}
function list() {
  return rows.map(r => '<div class="line"><div><strong>' + esc(r.name || r.ref) + '</strong><small>' + esc([r.id || 'Nouvel article', r.name && r.ref !== r.name ? r.ref : '', dossier(r), proj(r)].filter(Boolean).join(' · ')) + '</small></div><div>' + [r.l, r.w, r.h].map(x => esc(x || '—')).join(' × ') + ' cm<small>' + esc(r.p ? r.p + ' kg' : 'Poids à compléter') + '</small></div><b>Qté ' + esc(r.q) + '</b></div>').join('') || '<p class="pad">Ajoutez un article ou recherchez un N° ESI existant.</p>';
}
const blank = () => ({
  ref: '',
  name: '',
  q: 1
});
let draft = blank(),
  expanded = new Set();
const item = i => i === rows.length ? draft : rows[i];
const cols = {
  name: 'Désignation',
  ref: 'Référence',
  project: 'Projet / Expo',
  q: 'Qté',
  d: 'N° dossier',
  l: 'Longueur (cm)',
  w: 'Largeur (cm)',
  h: 'Hauteur (cm)',
  p: 'Poids (kg)'
};
function cell(i, k) {
  const r = item(i),
    num = ['l', 'w', 'h', 'p', 'q'].includes(k),
    q = k === 'q';
  const value = k === 'project' ? proj(r) : k === 'd' ? dossier(r) : r[k];
  return '<label><span>' + cols[k] + '</span><input id="x' + i + k + '" aria-label="' + cols[k] + ' ligne ' + (i + 1) + '" data-k="' + k + '" data-i="' + i + '" autocomplete="off" value="' + esc(value) + '" placeholder="' + (k === 'name' ? 'Désignation ou référence' : k === 'ref' ? 'Facultative' : k === 'project' ? 'Projet requis' : '—') + '" ' + (r.id && k !== 'project' ? 'readonly tabindex="-1" ' : '') + (num ? 'type="number" ' + (q ? 'min="1" max="500" step="1"' : 'min="0" max="1000000" step="any" inputmode="decimal"') : 'maxlength="' + (k === 'name' ? 500 : k === 'ref' ? 150 : k === 'd' ? 60 : 250) + '"') + '></label>';
}
function line(i) {
  const r = item(i),
    fresh = i === rows.length;
  return '<div class="entry ' + (fresh ? 'new' : '') + '" id="entry' + i + '"><div class="cells"><b class="idx">' + (fresh ? '＋' : i + 1) + '</b>' + ['name', 'ref', 'project', 'q', 'l', 'w', 'h', 'p'].map(k => cell(i, k)).join('') + '<div class="tools">' + (fresh ? '<button class="main" onclick="commit(true)" title="Valider et passer à la suite (Entrée)">✓ Valider</button>' : '<button class="plain" title="Dupliquer la ligne" onclick="copyLine(' + i + ')" ' + (r.id ? 'disabled' : '') + '>Dupliquer</button>') + '<button title="Changer le dossier de cette ligne" aria-expanded="' + expanded.has(r) + '" onclick="toggleExtra(' + i + ')">Dossier</button><button class="danger" title="' + (fresh ? 'Effacer la saisie' : 'Retirer la ligne') + '" onclick="removeRow(' + i + ')">×</button></div></div>' + '<div class="extras" id="extra' + i + '" ' + (expanded.has(r) ? '' : 'hidden') + '>' + ['d'].map(k => cell(i, k)).join('') + '</div><div class="rowinfo" id="info' + i + '"></div><div class="problem" role="alert" id="err' + i + '"></div></div>';
}
function toggleExtra(i) {
  let r = item(i),
    x = $('extra' + i);
  x.hidden = !x.hidden;
  if (x.hidden) expanded.delete(r);else expanded.add(r);
  $('entry' + i).querySelector('[aria-expanded]').setAttribute('aria-expanded', !x.hidden);
}
function goods() {
  $('two').innerHTML = '<div class="panel"><div class="head"><i data-i="box"></i><h2>Marchandises prévues</h2><small id="context"></small><button onclick="openSearch()">Base Articles</button></div><div class="note"><kbd>Tab</kbd> Champ suivant &nbsp; · &nbsp; <kbd>Entrée</kbd> Valider et passer à la ligne suivante &nbsp; · &nbsp; Dimensions en cm et poids unitaire en kg · Facultatifs</div><div class="cells labels"><span>N°</span><span>Désignation</span><span>Référence</span><span>Projet / Expo *</span><span>Qté</span><span title="Longueur">L (cm)</span><span title="Largeur">l (cm)</span><span title="Hauteur">H (cm)</span><span>Poids (kg)</span><span></span></div>' + Array.from({
    length: rows.length + 1
  }, (_, i) => line(i)).join('') + '<div class="head"><small id="saved" role="status"></small><small class="right">Projet obligatoire pour chaque article. Indique aussi la référence ou la désignation.</small></div></div>';
  $('context').textContent = v('client') + ' · Dossier ' + v('dos');
  $('saved').textContent = rows.length + ' ligne' + (rows.length === 1 ? '' : 's') + ' dans le brouillon';
  for (let i = 0; i <= rows.length; i++) hint(i);
  draw();
  summary();
  schedule();
}
function focusCell(i, k = 'name') {
  const x = $('x' + i + k);
  if (!x) return;
  x.focus({
    preventScroll: true
  });
  if (x.type !== 'number') x.select();
  if (x.getBoundingClientRect().bottom > innerHeight - 115 || x.getBoundingClientRect().top < 0) x.scrollIntoView({
    block: 'center'
  });
}
function errorAt(i, k, msg) {
  if (k === 'd' && $('extra' + i).hidden) toggleExtra(i);
  $('err' + i).textContent = msg;
  focusCell(i, k);
  return false;
}
function check(i) {
  const r = item(i);
  if (!(String(r.name || '').trim() || String(r.ref || '').trim())) return errorAt(i, 'name', 'Indique la désignation ou la référence.');
  if (!String(proj(r)).trim()) return errorAt(i, 'project', 'Précise le projet pour cette ligne.');
  if (!Number.isInteger(+r.q) || +r.q < 1 || +r.q > 500) return errorAt(i, 'q', 'Quantité entière de 1 à 500.');
  for (const k of ['l', 'w', 'h', 'p']) if (!$('x' + i + k).validity.valid) return errorAt(i, k, 'Vérifie cette mesure.');
  if (totals()[0] + (r === draft ? +r.q : 0) > 500) return errorAt(i, 'q', '500 unités maximum par avis.');
  if (r === draft && rows.length >= 100) return errorAt(i, 'name', '100 lignes maximum par avis.');
  return true;
}
function commit(focus) {
  if (!check(rows.length)) return false;
  draft.q = +draft.q;
  rows.push(draft);
  draft = blank();
  goods();
  if (focus) focusCell(rows.length);
  return true;
}
function dirty() {
  return ['l', 'w', 'h', 'p'].some(k => !$('x' + rows.length + k).validity.valid) || Object.keys(draft).some(k => k === 'q' ? +draft.q !== 1 : !!draft[k]);
}
function finish() {
  for (let i = 0; i < rows.length; i++) if (!check(i)) return false;
  return !dirty() || commit(false);
}
function copyLine(i) {
  if (!check(i)) return;
  if (dirty() && !confirm('Remplacer la ligne en cours par cette copie ?')) return;
  draft = {
    ...rows[i],
    project: ''
  };
  goods();
  focusCell(rows.length, 'project');
}
function removeRow(i) {
  if (i === rows.length) draft = blank();else rows.splice(i, 1);
  goods();
  focusCell(rows.length);
}
$('two').oninput = e => {
  const x = e.target,
    k = x.dataset.k;
  if (!k) return;
  const i = +x.dataset.i,
    r = item(i);
  r[k] = x.value;
  if (k === 'd' && x.value === v('dos')) r[k] = '';
  $('err' + i).textContent = '';
  hint(i);
  summary();
  if (k === 'ref' || k === 'd') schedule();
};
$('two').onkeydown = e => {
  const x = e.target,
    k = x.dataset.k;
  if (!k || e.isComposing || e.shiftKey) return;
  const i = +x.dataset.i;
  if (e.key === 'Enter' || e.key === 'Tab' && k === 'p') {
    e.preventDefault();
    if (e.repeat) return;
    if (e.key === 'Enter' && (k === 'name' || k === 'ref') && !proj(item(i)).trim() && (item(i).name || item(i).ref)) {
      focusCell(i, 'project');
      return;
    }
    if (i === rows.length) {
      commit(true);
      return;
    }
    if (check(i)) {
      let j = i + 1;
      focusCell(j, item(j).id ? 'project' : 'name');
    }
  }
};
function review() {
  return '<div class="panel review"><div class="head"><h2>' + esc(v('client') || 'Client à préciser') + ' · Dossier ' + esc(v('dos') || '—') + '</h2><b>' + esc(v('date').split('-').reverse().join('/') + ' ' + v('time')) + '</b></div><div class="grid wraptext">' + [['Coordination', v('coord')], ['Expéditeur', v('name0'), v('contact0'), v('address0')], ['Transporteur', v('name1'), v('contact1'), v('address1'), v('refT')]].map(([k, ...a]) => '<div><small>' + k + '</small>' + esc(a.filter(Boolean).join(' · ') || 'Non renseigné') + '</div>').join('') + '</div>' + list() + '</div>';
}
function preview() {
  if (step === 1 && !finish()) return;
  modal('Aperçu de l’avis d’arrivée · Brouillon', review() + '<p class="wraptext">' + esc(v('comment')) + '</p><p>' + esc(files.map(f => f.name).join(' · ')) + '</p><div class="actions"><button onclick="window.print()">Imprimer / PDF</button></div>');
}
function docs() {
  $('docs').innerHTML = files.map((f, i) => '<div class="line"><div>' + esc(f.name) + '</div><button class="plain danger" onclick="files.splice(' + i + ',1);docs()">Retirer</button></div>').join('');
}
function addFiles(a) {
  if (a.length + files.length > 20) return alert('20 pièces jointes maximum.');
  files.push(...a);
  docs();
}
$('files').onchange = e => {
  addFiles(e.target.files);
  e.target.value = '';
};
$('drop').ondragover = e => {
  e.preventDefault();
  $('drop').classList.add('over');
};
$('drop').ondragleave = () => $('drop').classList.remove('over');
$('drop').ondrop = e => {
  e.preventDefault();
  $('drop').classList.remove('over');
  addFiles(e.dataTransfer.files);
};
function go(n) {
  if (step === 1 && n === 1) return;
  if (step === 1 && n === 2 && !finish()) return;
  if (n > 0 && step === 0 && (!$('info').reportValidity() || !v('dos') || !v('client') || !v('coord'))) return;
  if (step === 0 && n > 0 && rows.some(r => r.id && r.client.toLowerCase() !== v('client').toLowerCase())) {
    if (!confirm('Des articles existants sont liés à un autre client. Les retirer pour changer de client ?')) return;
    rows = rows.filter(r => !r.id || r.client.toLowerCase() === v('client').toLowerCase());
  }
  if (step === 0 && n === 2) {
    go(1);
    return go(2);
  }
  if (n === 2 && (!rows.length || rows.some(r => !proj(r)))) {
    go(1);
    return note('Marchandises à compléter', 'Ajoute au moins une ligne et précise un projet pour chacune.');
  }
  $('status').classList.remove('danger');
  step = n;
  ['one', 'two', 'three'].forEach((id, i) => $(id).hidden = n !== i);
  document.querySelectorAll('.steps button').forEach((b, i) => {
    b.classList.toggle('on', i === n);
    b.setAttribute('aria-current', i === n ? 'step' : 'false');
  });
  if (n === 1) goods();
  if (n === 2) $('review').innerHTML = review();
  summary();
  $('prev').textContent = n ? '← Retour' : 'Annuler';
  $('next').textContent = ['Marchandises →', 'Vérifier l’avis →', 'Créer l’avis d’arrivée'][n];
  $('next').className = (n === 2 ? 'green' : 'main') + ' right';
  $('status').textContent = ['* Champs obligatoires', 'Les totaux excluent les mesures inconnues.', 'Vérifie les informations avant la création.'][n];
  window.scrollTo(0, 0);
  if (n === 1) focusCell(rows.length);
}
function url(base, params) {
  const u = new URL(base, location.origin);
  for (const [k, v] of Object.entries(params)) u.searchParams.set(k, v);
  return u;
}
async function call(input, options = {}) {
  const res = await fetch(input, {
    cache: 'no-store',
    ...options
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok || !data.ok) throw Error(data.error || 'Opération non confirmée.');
  return data;
}
const form = $('common-avis'),
  matchesUI = window.ESIReceptionMatches;
let busy = false,
  lookupSequence = 0,
  searchSequence = 0,
  duplicateSequence = 0,
  duplicateTimer,
  visibleToken = '';
function statusMessage(text, error = false) {
  $('status').textContent = text;
  $('status').classList.toggle('danger', error);
}
function payload() {
  const contact = i => ({
    nom: v('name' + i),
    adresse: v('address' + i),
    contact: v('contact' + i)
  });
  return {
    dossier_ref: v('dos'),
    client: v('client'),
    coordinateur: v('coord'),
    date_reception_prevue: v('date'),
    heure_reception_prevue: v('time'),
    expediteur: contact(0),
    transporteur: {
      ...contact(1),
      reference: v('refT')
    },
    commentaire: v('comment'),
    items: rows.map(toItem)
  };
}
function toItem(r) {
  return {
    esi_id: r.id || '',
    dossier: dossier(r).trim(),
    projet: proj(r).trim(),
    quantite: String(Number(r.q)),
    description: (r.name || '').trim(),
    reference: (r.ref || '').trim(),
    longueur_cm: r.l || '',
    largeur_cm: r.w || '',
    hauteur_cm: r.h || '',
    poids_kg: r.p || ''
  };
}
function hint(i) {
  const r = item(i);
  $('info' + i).textContent = [r.id, r.d && r.d !== v('dos') ? 'Dossier ' + r.d : ''].filter(Boolean).join(' · ');
}
function useExisting(a, i = -1) {
  if (busy) return;
  if (rows.some(r => r.id === a.esi_id)) return alert('Cet article est déjà dans cet avis.');
  if (i < 0 && (rows.length >= 100 || totals()[0] >= 500)) return alert('Limite de l’avis atteinte.');
  if (i >= 0 && Number(item(i).q) !== 1) return alert('Un numéro ESI correspond à une seule unité. Sépare les quantités avant le rattachement.');
  if (i >= 0 && !confirm('Remplacer cette ligne par la fiche ' + a.esi_id + ' ? Le projet sera à renseigner.')) return;
  const measure = x => String(x ?? '').replace(',', '.');
  const r = {
    id: a.esi_id,
    d: a.dossier,
    client: v('client'),
    name: a.description,
    ref: a.reference,
    project: '',
    q: 1,
    l: measure(a.longueur_cm),
    w: measure(a.largeur_cm),
    h: measure(a.hauteur_cm),
    p: measure(a.poids_kg)
  };
  if (i < 0) rows.push(r);else if (i === rows.length) {
    rows.push(r);
    draft = blank();
  } else rows[i] = r;
  $('modal').close();
  goods();
  focusCell(i < 0 ? rows.length - 1 : i, 'project');
}
function openSearch() {
  modal('Base Articles · ' + v('client'), '<div class="fields">' + field('sd', 'N° dossier', v('dos')) + field('sq', 'Recherche', '', 'N° ESI, référence ou désignation') + '</div><div class="actions"><button id="find">Rechercher</button></div><div id="results" role="status"></div>');
  const run = async () => {
    const seq = ++searchSequence,
      target = $('results');
    target.textContent = 'Recherche…';
    try {
      const res = await call(url(form.dataset.articles, {
        dossier: v('sd'),
        client: v('client'),
        q: v('sq')
      }));
      if (seq !== searchSequence) return;
      target.textContent = res.more ? '100 premiers résultats. Affinez la recherche.' : res.items.length + ' article(s)';
      for (const a of res.items) {
        const row = document.createElement('div'),
          label = document.createElement('div'),
          button = document.createElement('button');
        row.className = 'line';
        label.textContent = [a.esi_id, a.reference, a.description, a.projet].filter(Boolean).join(' · ');
        button.textContent = 'Ajouter';
        button.onclick = () => useExisting(a);
        row.append(label, button);
        target.append(row);
      }
    } catch (e) {
      if (seq === searchSequence) target.textContent = e.message;
    }
  };
  $('find').onclick = run;
  $('sd').onkeydown = $('sq').onkeydown = e => {
    if (e.key === 'Enter') {
      e.preventDefault();
      run();
    }
  };
  $('sq').focus();
  run();
}
async function lookup() {
  const seq = ++lookupSequence,
    d = v('dos'),
    target = $('lookup');
  if (!d) return;
  target.textContent = 'Vérification du dossier…';
  try {
    const x = await call(url(form.dataset.look, {
      dossier: d
    }));
    if (seq !== lookupSequence || d !== v('dos') || busy || step !== 0) return;
    if (x.client && v('client') && v('client').toLowerCase() !== x.client.toLowerCase()) {
      target.textContent = 'Client connu du dossier : ' + x.client + '. Vérifie la sélection.';
      return;
    }
    if (x.client && !$('client').readOnly) $('client').value = x.client;
    if (x.coordinateur && (!v('coord') || v('coord') === $('coord').defaultValue)) $('coord').value = x.coordinateur;
    target.textContent = 'Dossier vérifié.';
    summary();
  } catch (e) {
    if (seq === lookupSequence) target.textContent = e.message;
  }
}
$('dos').oninput = () => {
  ++lookupSequence;
  $('lookup').textContent = '';
};
$('dos').onchange = lookup;
async function reviewMatches(items) {
  return call(form.dataset.duplicates, {
    method: 'POST',
    headers: {
      'X-ESI-CSRF': form.dataset.csrf,
      'Content-Type': 'application/json'
    },
    body: JSON.stringify({
      client: v('client'),
      dossier_ref: v('dos'),
      items
    })
  });
}
function showMatches(review) {
  visibleToken = review.token;
  for (const [index, found] of Object.entries(review.matches)) {
    const panel = matchesUI.panel();
    $('entry' + index).append(panel);
    matchesUI.render(panel, found, a => useExisting(a, Number(index)));
  }
}
function schedule() {
  const seq = ++duplicateSequence;
  clearTimeout(duplicateTimer);
  visibleToken = '';
  $('two').querySelectorAll('.esi-match-panel').forEach(p => p.remove());
  const items = rows.map(toItem);
  if (draft.ref && draft.ref.trim()) items.push(toItem(draft));
  if (items.length > 100 || !items.some(r => r.reference && !r.esi_id)) return;
  duplicateTimer = setTimeout(async () => {
    try {
      const review = await reviewMatches(items);
      if (seq === duplicateSequence && step === 1 && !busy) showMatches(review);
    } catch (e) {
      if (seq === duplicateSequence && step === 1) statusMessage(e.message, true);
    }
  }, 650);
}
async function advance() {
  if (busy) return;
  if (step < 2) return go(step + 1);
  busy = true;
  form.inert = true;
  clearTimeout(duplicateTimer);
  ++duplicateSequence;
  const raw = payload();
  try {
    statusMessage('Vérification des articles…');
    const review = await reviewMatches(raw.items);
    if (matchesUI.hasMatches(review)) {
      if (visibleToken !== review.token) {
        go(1);
        clearTimeout(duplicateTimer);
        showMatches(review);
        statusMessage('Vérifie les correspondances avant de créer l’avis.', true);
        $('two').querySelector('.esi-match-panel')?.scrollIntoView({
          block: 'center'
        });
        return;
      }
      if (!confirm('Les marchandises signalées sont-elles bien distinctes des articles existants ?')) {
        go(1);
        return;
      }
      raw.duplicate_confirmation = review.token;
    }
    const body = new FormData();
    body.append('csrf', form.dataset.csrf);
    body.append('avis', JSON.stringify(raw));
    for (const file of files) body.append('files', file);
    statusMessage('Création de l’avis…');
    const result = await call(form.dataset.save, {
      method: 'POST',
      headers: {
        'X-ESI-CSRF': form.dataset.csrf
      },
      body
    });
    form.replaceChildren();
    const panel = document.createElement('div'),
      title = document.createElement('h1'),
      link = document.createElement('a');
    panel.className = 'panel pad';
    title.textContent = 'Avis ' + result.id + ' créé';
    link.href = form.dataset.scope === 'pymo' ? '/agent-pymo/receptions' : '/gestion-reception';
    link.textContent = 'Voir les réceptions';
    panel.append(title, link);
    form.append(panel);
    window.scrollTo(0, 0);
  } catch (e) {
    statusMessage(e.message, true);
  } finally {
    busy = false;
    form.inert = false;
  }
}
$('info').oninput = summary;
$('transport').querySelectorAll('input').forEach(x => x.maxLength = x.id.startsWith('address') ? 1000 : 250);
draw();
go(0);
if (v('dos')) lookup();
