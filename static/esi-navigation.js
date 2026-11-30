(() => {
  'use strict';
  const selector = 'button,a,[role="button"],input[type="button"],input[type="submit"]';
  const normalize = value => String(value || '').normalize('NFD').replace(/[\u0300-\u036f]/g,'').toLowerCase().trim().replace(/^[\s←‹«⌂]+/,'');
  const secondaryClass = 'esi-nav-secondary';
  const buttonLike = 'button,[role="button"],input[type="button"],input[type="submit"],a.btn,a.button,a[class*="btn-"],a[class*="-btn"],a[class*="button"]';
  const ownClasses = new Set(['esi-nav-close','esi-nav-back',secondaryClass]);
  const externalClasses = value => String(value || '').split(/\s+/).filter(v => v && !ownClasses.has(v)).sort().join(' ');
  function classify(el) {
    const labels = [el.textContent,el.getAttribute('aria-label'),el.getAttribute('title'),el.value].map(normalize);
    const close = labels.some(v => /^fermer(?:\s|$|×)/.test(v) || /^(×|✕|✖)$/.test(v)) || el.matches('.modal-close,[data-close],.esi-chat-dialog-close');
    const back = !close && (labels.some(v => /^(retour(?:\s|$)|modifier les parametres(?:\s|$)|precedent(?:\s|$)|page precedente(?:\s|$)|etape precedente(?:\s|$)|mois precedent(?:\s|$))/.test(v)) || /history\s*\.\s*back\s*\(/.test(el.getAttribute('onclick') || '') || el.matches('.catalogueReturn,.esi-return,#backBtn,#backCatalogue,#editCalc'));
    el.classList.toggle('esi-nav-close',close);
    el.classList.toggle('esi-nav-back',back);
    // Inspect the original computed background, not the previously applied tint.
    if (el.classList.contains(secondaryClass)) el.classList.remove(secondaryClass);
    const special = el.matches('.danger,.delete,.destructive,.warning,.success,.status,.alert,[class*="danger"],[class*="delete"],[class*="status"],[class*="warning"],[class*="alert"]') || labels.some(v => /^(supprimer|effacer|annuler le ticket|delete)(?:\s|$)/.test(v));
    if (!close && !back && !special && el.matches(buttonLike)) {
      const style = getComputedStyle(el);
      if (style.backgroundColor === 'rgb(255, 255, 255)' && style.backgroundImage === 'none') el.classList.add(secondaryClass);
    }
  }
  function scan(root) {
    if (root.nodeType !== 1 && root.nodeType !== 9) return;
    if (root.matches?.(selector)) classify(root);
    root.querySelectorAll(selector).forEach(classify);
  }
  scan(document);
  new MutationObserver(records => {
    for (const record of records) {
      if (record.type === 'attributes' && record.attributeName === 'class' && externalClasses(record.oldValue) === externalClasses(record.target.getAttribute('class'))) continue;
      const target = record.target.nodeType === 1 ? record.target : record.target.parentElement;
      const parent = target?.closest(selector);
      if (parent) classify(parent);
      record.addedNodes.forEach(scan);
    }
  }).observe(document.body,{subtree:true,childList:true,characterData:true,attributes:true,attributeOldValue:true,attributeFilter:['aria-label','title','value','class','style','disabled']});
})();
