"""Pure, deliberately strict client-scoping and agenda helpers for AGENT_PYMO."""
from datetime import datetime
import unicodedata

def clean(value):
    return str(value if value is not None else '').strip()

def is_pymo(value):
    return clean(value).casefold() == 'pymo'

def norm(value):
    return ''.join(c for c in unicodedata.normalize('NFD', clean(value).casefold()) if not unicodedata.combining(c))

def first(*values):
    return next((clean(v) for v in values if clean(v) not in ('', '-')), '')

def obj(value):
    return value if isinstance(value, dict) else {}

def module_kind(t):
    m = norm(t.get('module')).replace('’', "'")
    if m == "avis d'arrivee": return 'arrival'
    if m == "demande d'enlevement": return 'pickup'
    if m == 'sortie de stock': return 'exit'
    if m == 'mise en caisse': return 'packing'
    return ''

def ticket_data(t):
    k = module_kind(t)
    keys = {'arrival': ('avisArrivee','avis_arrivee'), 'pickup': ('enlevement','extraction','ocrData','ocr_data'),
            'exit': ('sortieStock','sortie','bonSortie','bon_sortie'), 'packing': ('miseEnCaisse',)}
    return next((obj(t.get(x)) for x in keys.get(k,()) if obj(t.get(x))), {})

def ticket_client(t):
    x = ticket_data(t)
    # The explicit business client is authoritative. Preteur is only a legacy fallback.
    explicit = first(x.get('client'), x.get('customer'), t.get('client'))
    if explicit: return explicit
    if module_kind(t) in ('arrival','pickup'):
        return 'PYMO' if is_pymo(t.get('dossier')) else ''
    return first(t.get('preteur'),t.get('dossier') if is_pymo(t.get('dossier')) else '')

def matches_ticket(t):
    return is_pymo(ticket_client(t))

def valid_date(value):
    v = clean(value)
    for fmt in ('%Y-%m-%d','%d/%m/%Y','%d/%m/%y'):
        try: return datetime.strptime(v,fmt).date().isoformat()
        except ValueError: pass
    return ''

def quantity(value, default=1):
    try:
        n = float(clean(value).replace(',','.'))
        return max(0,int(n))
    except (ValueError,TypeError,OverflowError): return default

def counts(items):
    total = received = 0
    for i in items:
        if not isinstance(i,dict): continue
        planned = max(1,quantity(i.get('quantite') or i.get('qty')))
        got = quantity(i.get('quantite_recue_totale'), planned if i.get('receptionne') is True else 0)
        total += planned
        received += min(planned,got)
    return total, received

def ticket_summary(t, today, all_clients=False):
    if not all_clients and not matches_ticket(t): return None
    kind = module_kind(t)
    if not kind: return None
    x = ticket_data(t)
    items = x.get('items') if isinstance(x.get('items'),list) else []
    if not items and kind == 'pickup' and isinstance(t.get('items'),list): items=t['items']
    total,received=counts(items)
    d = first(x.get('date_reception_prevue'),t.get('date_reception_prevue'),t.get('dateEmballage')) if kind=='arrival' else first(x.get('date_enlevement'),x.get('dateEnlevement'),x.get('date_chantier'),x.get('date'),t.get('dateRdv')) if kind=='pickup' else first(x.get('date_sortie_prevue'),x.get('date_souhaitee'),t.get('dateRdv'),t.get('dateEmballage'))
    date = valid_date(d)
    status = norm(t.get('status'))
    final_status = status in ('termine','terminee','valide','validee')
    complete = status.startswith('annul') or (received>=total if kind in ('arrival','pickup') and total>0 else final_status)
    if kind=='exit' and (x.get('validee') or x.get('sortie_validee_le')): complete=True
    if kind=='packing' and x.get('appliquee_le'): complete=True
    if status.startswith('annul'): label='Annulé'
    elif complete: label='Terminé'
    elif not date: label='À planifier'
    elif date < today: label='En retard'
    elif date == today: label='Aujourd’hui'
    else: label='À venir'
    dossier=first(x.get('dossier_ref'),x.get('numero_dossier'),x.get('dossier_numero'),x.get('dossier'),t.get('numeroDossier'),t.get('dossier'))
    return dict(id=clean(t.get('id')),kind=kind,dossier=dossier,
                project=first(x.get('projet'),x.get('exhibition'),t.get('expo'),t.get('objet')),
                ref=first(x.get('numero_bon'),t.get('ref')),date=date,
                heure=first(x.get('heure_enlevement'),x.get('heure_reception_prevue'),x.get('heure_reception'),x.get('heure_sortie'),t.get('heureRdv')),
                total=total or len(x.get('esi_ids') or []),received=received,complete=complete,label=label,
                status=first(t.get('status')), coord=first(x.get('coordinateur'),x.get('charge_projet'),t.get('chargeProjet')),
                items=[dict(reference=first(i.get('reference'),i.get('ref')),description=first(i.get('description'),i.get('designation')),
                            dossier=first(i.get('dossier'),dossier),projet=first(i.get('projet')),
                            quantity=max(1,quantity(i.get('quantite') or i.get('qty')))) for i in items if isinstance(i,dict)])

def agenda_key(summary):
    return (summary['date'] or '9999-12-31', summary.get('heure') or '99:99', summary['id'])
