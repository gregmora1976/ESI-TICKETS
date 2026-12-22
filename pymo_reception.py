"""Contrôles purs du parcours Agent PYMO : avis à réceptionner et répartition."""
from collections import defaultdict
from hashlib import sha256
import json
from pymo_scope import clean, first, norm, is_pymo, module_kind, ticket_data, matches_ticket, quantity, ticket_summary, agenda_key

PACK_TYPES=('Softpack','Carton','Caisse bois')

def positive_int(value, label, low=0, high=500):
    if type(value) is not int or not low<=value<=high:
        raise ValueError(f'{label} : valeur entière comprise entre {low} et {high}.')
    return value

def arrival_info(ticket, all_clients=False):
    if not ticket or (not all_clients and not matches_ticket(ticket)) or module_kind(ticket)!='arrival' or norm(ticket.get('status')).startswith('annul'):
        return None
    data=ticket_data(ticket)
    # Le circuit natif utilise exactement ce client pour ses écritures.
    client=clean(data.get('client') or (ticket.get('dossier') if is_pymo(ticket.get('dossier')) else ''))
    if not client or (not all_clients and not is_pymo(client)): return None
    dossier=first(data.get('dossier_ref'),ticket.get('dossier'))
    rows=[]
    for idx,item in enumerate(data.get('items') or []):
        if not isinstance(item,dict): continue
        planned=max(1,quantity(item.get('quantite') or 1))
        got=quantity(item.get('quantite_recue_totale'),planned if item.get('receptionne') else 0)
        got=min(planned,got)
        raw_ids=item.get('esi_ids') or []
        if not isinstance(raw_ids,list): raise ValueError('Liste des numéros ESI incohérente.')
        ids=[clean(v) for v in raw_ids if clean(v)]
        if not ids and clean(item.get('esi_id')): ids=[clean(item.get('esi_id'))]
        rows.append(dict(index=idx,dossier=first(item.get('dossier'),dossier),
                         project=clean(item.get('projet')) if 'projet' in item else first(data.get('projet'),ticket.get('expo'),ticket.get('objet')),
                         reference=first(item.get('reference'),item.get('ref')),description=first(item.get('description'),item.get('designation')),
                         planned=planned,received=got,remaining=planned-got,ids=ids))
    total=sum(r['planned'] for r in rows); received=sum(r['received'] for r in rows)
    # Hash des données réellement utilisées, empêche une soumission sur un avis modifié.
    version=digest([ticket.get('id'),ticket.get('status'),data,ticket.get('receptionsAvisArrivee'),ticket.get('receptionAvisArrivee')])
    return dict(id=clean(ticket.get('id')),client=client,dossier=dossier,rows=rows,total=total,received=received,remaining=total-received,version=version)

def digest(value):
    return sha256(json.dumps(value,ensure_ascii=False,sort_keys=True,default=str).encode()).hexdigest()

def pending_arrivals(tickets,today):
    result=[]
    for t in tickets:
        a=arrival_info(t)
        if not a or not a['remaining']: continue
        s=ticket_summary(t,today)
        # Expose only business summary + received/remaining, never raw linked fields.
        label='À planifier' if not s['date'] else 'En retard' if s['date']<today else 'Aujourd’hui' if s['date']==today else 'À venir'
        result.append(dict(s,total=a['total'],received=a['received'],remaining=a['remaining'],complete=False,label=label,dossiers=sorted({r['dossier'] for r in a['rows'] if r['dossier']})))
    return sorted(result,key=agenda_key)

def selected_rows(info, selections):
    if not isinstance(selections,list) or not 1<=len(selections)<=500: raise ValueError('Sélectionnez les articles réellement reçus.')
    indexed={r['index']:r for r in info['rows']}
    result=[];seen=set();count=0
    for s in selections:
        if not isinstance(s,dict): raise ValueError('Sélection invalide.')
        idx=positive_int(s.get('index'),'Ligne',0,100000)
        row=indexed.get(idx)
        if not row or idx in seen or not row['remaining']: raise ValueError('Ligne déjà reçue ou sélection invalide.')
        seen.add(idx)
        qty=positive_int(s.get('quantite_recue'),'Quantité reçue',1,min(500,row['remaining']))
        parts=positive_int(s.get('parts',1),'Nombre de parties',1,20)
        project=clean(s.get('projet'))[:250]
        if not project: raise ValueError('Renseignez le projet de chaque ligne sélectionnée.')
        count+=qty*parts
        if count>500: raise ValueError('500 unités physiques maximum par réception. Réceptionnez en plusieurs fois.')
        result.append(dict(row,quantite_recue=qty,parts=parts,projet=project))
    return sorted(result,key=lambda r:r['index'])

def pack_assignments(units, groups, assignments):
    """Les clés de répartition correspondent exactement aux unités réellement libres."""
    free={u['key']:u for u in units if not u.get('prepacking')}
    if not isinstance(groups,list) or len(groups)>len(free) or len(groups)>500:
        raise ValueError('Nombre de nouveaux Pre-packings incorrect.')
    if any(v not in PACK_TYPES for v in groups): raise ValueError('Choisissez le type de chaque nouveau Pre-packing.')
    if not isinstance(assignments,list) or len(assignments)!=len(free):
        raise ValueError('Chaque unité libre doit être répartie dans un nouveau Pre-packing.')
    seen=set();dossiers={};native=[]
    for a in assignments:
        if not isinstance(a,dict): raise ValueError('Répartition invalide.')
        key=a.get('key')
        if not isinstance(key,str) or key not in free or key in seen: raise ValueError('Unité absente ou répétée.')
        seen.add(key); u=free[key]
        group=positive_int(a.get('group'),'Pre-packing',0,len(groups)-1)
        if group in dossiers and dossiers[group]!=u['dossier']:
            raise ValueError('Un Pre-packing ne peut pas contenir des articles de dossiers différents.')
        dossiers[group]=u['dossier']
        native.append(dict(index=u['index'],unit_offset=u['unit_offset'],part_index=u['part_index'],colis_index=group))
    if set(dossiers)!=set(range(len(groups))): raise ValueError('Chaque nouveau Pre-packing doit contenir au moins une unité.')
    return native
