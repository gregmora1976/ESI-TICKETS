/* Fonctions de navigation partagées. Aucune requête ou écriture métier. */
(() => {
  'use strict';
  const dirty = new Set();
  const maxAge = 8 * 60 * 60 * 1000;
  let attached = false;
  function warn(e) { e.preventDefault(); e.returnValue = ''; }
  function markDirty(key, value = true) {
    if (value) dirty.add(key); else dirty.delete(key);
    if (dirty.size && !attached) { window.addEventListener('beforeunload', warn); attached = true; }
    if (!dirty.size && attached) { window.removeEventListener('beforeunload', warn); attached = false; }
  }
  function contextKey(name) {
    const nav = document.getElementById('esi-shell');
    return nav?.dataset.context ? 'esi.nav.v1:' + nav.dataset.context + ':' + location.pathname + ':' + name : '';
  }
  function readContext(name) {
    try {
      const key = contextKey(name);
      const raw = key ? JSON.parse(sessionStorage.getItem(key) || 'null') : null;
      if (!raw || typeof raw.at !== 'number' || Date.now() - raw.at > maxAge ||
          !raw.value || typeof raw.value !== 'object' || Array.isArray(raw.value)) return {};
      return raw.value;
    } catch (_) { return {}; }
  }
  function writeContext(name, value) {
    try {
      const key = contextKey(name);
      if (key) sessionStorage.setItem(key, JSON.stringify({at: Date.now(), value}));
    } catch (_) { /* Navigation toujours possible si stockage indisponible. */ }
  }
  function clearParam(name) {
    try {
      const url = new URL(location.href);
      if (!url.searchParams.has(name)) return;
      url.searchParams.delete(name);
      history.replaceState(history.state, '', url.pathname + url.search + url.hash);
    } catch (_) {}
  }
  function month(value) {
    if (typeof value !== 'string' || !/^\d{4}-(0[1-9]|1[0-2])$/.test(value)) return new Date();
    const [y, m] = value.split('-').map(Number);
    return y >= 1900 && y <= 2200 ? new Date(y, m - 1, 1) : new Date();
  }
  function monthKey(date) {
    return date.getFullYear() + '-' + String(date.getMonth() + 1).padStart(2, '0');
  }
  window.ESINavigation = {readContext, writeContext, clearParam, markDirty, month, monthKey};
  // Une session expirée est signalée sans redirection forcée ni rejeu de requête.
  function showExpired() {
    const nav = document.getElementById('esi-shell');
    if (!nav || document.getElementById('esi-shell-expired')) return;
    const link = document.createElement('a');
    link.id = 'esi-shell-expired'; link.className = 'esi-shell-expired';
    link.setAttribute('role', 'status');
    link.href = '/login?next=' + encodeURIComponent(location.pathname + location.search);
    link.textContent = 'Session expirée · Se reconnecter';
    nav.appendChild(link);
  }
  if (typeof window.fetch === 'function') {
    const originalFetch = window.fetch;
    window.fetch = function (...args) {
      return originalFetch.apply(this, args).then(response => {
        if (response.status === 401 || response.redirected) {
          try {
            const input = args[0];
            const url = new URL(typeof input === 'string' ? input : (input.url || String(input)), location.href);
            if (url.origin !== location.origin) return response;
            const api = ['/api/', '/agent-pymo/api/', '/devis-caisses/api/'].some(prefix => url.pathname.startsWith(prefix));
            const target = response.redirected && response.url ? new URL(response.url, location.href) : null;
            if ((response.status === 401 && api) || (target && target.origin === location.origin && target.pathname === '/login')) showExpired();
          } catch (_) {}
        }
        return response;
      });
    };
  }
  // Une page restaurée depuis l'historique ne doit pas montrer les données
  // de l'ancien compte : masquer l'instantané, puis revalider côté serveur.
  window.addEventListener('pagehide', event => {
    if (event.persisted && document.getElementById('esi-shell')) document.documentElement.setAttribute('data-esi-restoring', '1');
  });
  window.addEventListener('pageshow', event => {
    if (event.persisted && document.getElementById('esi-shell')) {
      // Le départ a déjà été accepté ; ne pas bloquer cette revalidation.
      dirty.clear();
      if (attached) { window.removeEventListener('beforeunload', warn); attached = false; }
      location.reload();
    }
  });
  function mount() {
    const nav = document.getElementById('esi-shell');
    if (!nav) return;
    const measure = () => document.documentElement.style.setProperty('--esi-shell-height', nav.getBoundingClientRect().height + 'px');
    measure();
    document.querySelectorAll('.topbar').forEach(el => {if (getComputedStyle(el).position === 'sticky') el.style.top = 'var(--esi-shell-height)';});
    if (typeof ResizeObserver === 'function') new ResizeObserver(measure).observe(nav);
    else window.addEventListener('resize', measure);
    // Les formulaires métiers conservent leurs gestionnaires existants. Seuls ces
    // formulaires de création sont surveillés ; aucun filtre ou nom n'est sauvegardé.
    const ids = ['form-caisse', 'form-devis', 'form-aller-voir', 'form-enlevement', 'form-avis-arrivee'];
    for (const id of ids) {
      const form = document.getElementById(id);
      if (!form) continue;
      for (const event of ['input', 'change', 'drop']) {
        form.addEventListener(event, e => {if (e.target?.name !== 'circuitCaisse') markDirty(id, true);}, true);
      }
      form.addEventListener('reset', () => markDirty(id, false));
    }
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', mount, {once: true});
  else mount();
})();
