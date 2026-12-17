"""Réceptions physiques PYMO et suivi des constats par élément effectivement reçu."""
from collections import defaultdict
import re
from datetime import datetime
from zoneinfo import ZoneInfo
from pymo_scope import clean, is_pymo, norm, first, obj, matches_ticket, module_kind, ticket_data

def stamp(value):
    value=clean(value)
    try:
        dt=datetime.fromisoformat(value.replace('Z','+00:00'))
    except ValueError:
        dt=None
        for pattern in ('%d/%m/%Y %H:%M:%S','%d/%m/%Y %H:%M','%d/%m/%Y'):
            try: dt=datetime.strptime(value,pattern); break
            except ValueError: pass
        if dt is None: return None
    return (dt if dt.tzinfo else dt.replace(tzinfo=ZoneInfo('Europe/Paris'))).timestamp()

def strings(value):
    return [clean(v) for v in value if isinstance(v,str) and re.fullmatch(r'ESI-[A-Za-z0-9_-]+',clean(v))] if isinstance(value,list) else []

def physical_receipts(tickets):
    """Jamais une quantité prévue, ni une réception annulée, ni un ESI non reçu."""
    receipts={}
    for t in tickets:
        kind=module_kind(t)
        if not matches_ticket(t) or kind not in ('arrival','pickup') or norm(t.get('status')).startswith('annul'):
            continue
        data=ticket_data(t)
        if kind=='arrival':
            records=t.get('receptionsAvisArrivee')
            if records is None:
                records=[t.get('receptionAvisArrivee')]
            cancelled=t.get('receptionsAvisArriveeAnnulees') or []
        else:
            records=data.get('bons_livraison') or []
            cancelled=data.get('bons_livraison_annules') or []
        ignored={clean(obj(v).get('reference')) for v in cancelled}
        for rec in records if isinstance(records,list) else []:
            if not isinstance(rec,dict): continue
            ref=clean(rec.get('reference')); tid=clean(t.get('id'))
            if not ref or not tid or ref in ignored or rec.get('annulee') or rec.get('receptionnee') is False: continue
            date=first(rec.get('receptionnee_le'),rec.get('created_at'),rec.get('date_reception'))
            when=stamp(date)
            if when is None: continue
            dossier=first(rec.get('numero_dossier'),data.get('dossier_ref'),data.get('numero_dossier'),t.get('numeroDossier'),t.get('dossier'))
            project=first(data.get('projet'),data.get('exhibition'),t.get('expo'))
            elements={}
            for item in rec.get('items') or []:
                if not isinstance(item,dict): continue
                ids=strings(item.get('esi_ids'))
                for esi in ids:
                    elements[esi]=dict(esi_id=esi,dossier=first(item.get('dossier'),dossier),
                                       project=first(item.get('projet'),project),
                                       reference=first(item.get('reference')),description=first(item.get('designation'),item.get('description')))
            for esi in strings(rec.get('article_esi_ids')):
                elements.setdefault(esi,dict(esi_id=esi,dossier=dossier,project=project,reference='',description=''))
            if not elements: continue
            receipts[(tid,ref)]=dict(ticket_id=tid,ref=ref,date=date,when=when,dossier=dossier,
                                    project=project,lieu=clean(rec.get('lieu_stockage')),elements=elements)
    return list(receipts.values())

def receipt_queue(receipts, articles, reports, actor_id, admin=False):
    """Un rapport lié prime. Un ancien rapport sans lien n'est attribué qu'à
    la dernière réception de cet ESI antérieure à sa création, dans le même dossier.
    Un constat de pre-packing couvre ses membres enregistrés au moment du constat."""
    index=defaultdict(list)
    for r in receipts:
        for esi,e in r['elements'].items():
            index[(esi,e['dossier'])].append(r)
    associated=defaultdict(list)
    valid={(r['ticket_id'],r['ref']):r for r in receipts}
    for report in reports:
        if not is_pymo(report.get('client')) or report.get('statut') not in ('En cours','Terminé'): continue
        ids=set(strings(report.get('member_esi_ids')))
        if clean(report.get('target_esi')): ids.add(clean(report['target_esi']))
        explicit=(clean(report.get('reception_ticket_id')),clean(report.get('reception_ref')))
        for esi in ids:
            candidates=index[(esi,clean(report.get('dossier')))]
            if any(explicit):
                match=valid.get(explicit)
                if match is None or match not in candidates: continue
            else:
                created=stamp(report.get('created_at'))
                earlier=[r for r in candidates if created is not None and r['when']<=created]
                if not earlier: continue
                latest=max(r['when'] for r in earlier)
                matches=[r for r in earlier if r['when']==latest]
                if len(matches)!=1: continue
                match=matches[0]
            associated[(match['ticket_id'],match['ref'],esi)].append(report)
    queue=[]
    for r in receipts:
        result=dict(r,items=[],done=0,pending=0,ongoing=0,unavailable=0)
        for esi,e in r['elements'].items():
            matched=associated[(r['ticket_id'],r['ref'],esi)]
            a=articles.get(esi)
            item=dict(e)
            if any(c['statut']=='Terminé' for c in matched):
                result['done']+=1
                item['state']='done'
            elif matched:
                result['ongoing']+=1
                item['state']='ongoing'
                resume=next((c for c in matched if admin or clean(c.get('owner_id'))==actor_id),None)
                if resume: item['resume_id']=resume['id']
            elif (not a or not is_pymo(a.get('client')) or clean(a.get('dossier'))!=e['dossier']
                  or a.get('categorie_metier') not in ('ARTICLE','PRE-PACKING')
                  or norm(a.get('statut_logistique')).startswith(('sorti','annul'))
                  or norm(a.get('lieu_stockage'))=='sorti'
                  or (clean(a.get('derniere_reception_ref')) and clean(a['derniere_reception_ref'])!=r['ref'])):
                item['state']='unavailable';result['unavailable']+=1
            else:
                item.update(state='pending',kind=a['categorie_metier'],
                            reference=first(a.get('reference'),e['reference']),description=first(a.get('description'),e['description']),
                            project=first(a.get('projet'),e['project']),lieu=first(r['lieu'],a.get('lieu_stockage')))
                result['pending']+=1
            result['items'].append(item)
        result['total']=len(result['items'])
        queue.append(result)
    return sorted(queue,key=lambda r:(-r['when'],r['ticket_id'],r['ref']))
