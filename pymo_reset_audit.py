"""Read-only PYMO backup, using existing REST transport and category resolver."""
from datetime import datetime, timezone
from collections import Counter


def snapshot(rest, public, has_history):
    rows = []
    offset = 0
    while True:
        page = rest('GET', 'articles', f'select=*&order=article_no.asc&offset={offset}&limit=500')
        if not isinstance(page, list):
            raise RuntimeError('Lecture incomplete')
        if not page:
            break
        rows.extend(page)
        offset += len(page)
        if offset > 100000:
            raise RuntimeError('Limite de lecture atteinte')
    ids = [str(r.get('esi_id') or '') for r in rows]
    if not all(ids) or len(ids) != len(set(ids)):
        raise RuntimeError('Identifiants manquants ou doublons pendant la lecture')
    selected = []
    kept = []
    for r in rows:
        p = public(r)
        if str(r.get('client') or '').strip().casefold() == 'pymo' and p['categorie_metier'] in ('ARTICLE', 'PRE-PACKING'):
            selected.append(r)
        else:
            kept.append(r)
    target_ids = {r['esi_id'] for r in selected}
    target_refs = {str(r.get('reference') or '').strip() for r in selected if public(r)['categorie_metier']=='PRE-PACKING'} - {''}
    def contains(v):
        if isinstance(v, dict): return any(contains(x) for x in v.values())
        if isinstance(v, list): return any(contains(x) for x in v)
        return isinstance(v, str) and v in target_ids
    links = [r for r in kept if contains(r) or str(r.get('dernier_colis') or '').strip() in target_refs]
    return {'version':'PYMO-AUDIT-1','timestamp':datetime.now(timezone.utc).isoformat(),
            'scope':'PYMO exact / ARTICLE + PRE-PACKING','counts':dict(Counter(public(r)['categorie_metier'] for r in selected)),
            'protected_history':[r['esi_id'] for r in selected if has_history(r)],
            'external_relation_candidates':links,'rows':selected,
            'warning':'Snapshot REST non transactionnel. Liens vers tickets et contraintes SQL non audites. Ne pas utiliser comme autorisation de suppression.'}
