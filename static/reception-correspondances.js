/* Composant commun : correspondances Articles. Aucun HTML provenant de la base. */
window.ESIReceptionMatches = (() => {
  'use strict';
  function el(tag, text, cls) {
    const node = document.createElement(tag);
    if (text) node.textContent = text;
    if (cls) node.className = cls;
    return node;
  }
  function render(target, matches, choose, physical = false) {
    target.replaceChildren();
    target.hidden = !matches.length;
    if (!matches.length) return;
    target.append(el('strong', 'Vérification Base Articles — ' + matches.length + ' correspondance(s)'));
    for (const a of matches) {
      const row = el('div', '', 'esi-match-row');
      row.append(el('strong', [a.esi_id, a.reference, a.description].filter(Boolean).join(' · ')));
      row.append(el('span', ['Dossier ' + a.dossier, a.projet, 'Statut : ' + (a.statut_logistique || 'non renseigné'), a.lieu_stockage && 'Lieu : ' + a.lieu_stockage].filter(Boolean).join(' · ')));
      row.append(el('span', [a.oeuvre_inventaire && 'Inventaire : ' + a.oeuvre_inventaire, a.oeuvre_reference && 'Réf. œuvre : ' + a.oeuvre_reference, a.artiste, a.oeuvre_titre].filter(Boolean).join(' · ')));
      row.append(el('span', a.reasons.join(' ; '), 'esi-match-reason'));
      if (choose && a.kind !== 'statut') {
        const button = el('button', 'Utiliser cet article existant', 'quiet');
        button.type = 'button';
        button.addEventListener('click', () => choose(a));
        row.append(button);
      }
      target.append(row);
    }
    target.append(el('p', physical
      ? 'Si c’est le même article sous un autre N° ESI, ne validez pas : faites corriger le rattachement de l’avis par le gestionnaire. Aucun ancien article ne sera fusionné automatiquement.'
      : 'Si la marchandise est différente, vous pourrez confirmer la création d’un nouvel article.'));
  }
  function panel() {
    const node = el('div', '', 'esi-match-panel');
    node.setAttribute('role', 'status');
    node.setAttribute('aria-live', 'polite');
    node.hidden = true;
    return node;
  }
  function hasMatches(review) { return Object.keys(review.matches || {}).length > 0; }
  return {render, panel, hasMatches};
})();
