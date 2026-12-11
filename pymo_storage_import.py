"""Explicit legacy PYMO packaging update; never writes artwork measurements."""
from collections import defaultdict, Counter
from io import BytesIO
from datetime import datetime
from urllib.parse import quote
import re
from openpyxl import load_workbook
from article_excel_update import pymo_headers, headers, norm, refkey, changes
from article_prepacking_import import text, number, DIMS


def run(content, commit, db, public, create, search, metrics, dossier, actor, selected=None):
    if not dossier: raise ValueError('Renseigner le dossier actuel PYMO')
    wb=load_workbook(BytesIO(content),data_only=True)
    groups=defaultdict(list); errors=[]; excluded=0
    try:
        it=wb.active.iter_rows(); first=[c.value for c in next(it,())]; h=pymo_headers(first)
        # Avoid collisions between historical identifiers and generic aliases.
        dh,_=headers([v if i not in h.values() else None for i,v in enumerate(first)])
        if not {'reference esi','designation','n de serie'}<=h.keys() or not set(DIMS)<=dh.keys(): raise ValueError('Colonnes historiques, numero de serie et dimensions Pre-packing requis')
        def red(c):
            return any(x is not None and x.type=='rgb' and str(x.rgb)[-6:].upper()=='FF0000' for x in (c.font.color,c.fill.fgColor))
        for n,r in enumerate(it,2):
            def v(k):
                i=(h|dh).get(k,-1); return text(r[i].value) if 0<=i<len(r) else ''
            legacy,serial,desc=v('reference esi'),v('n de serie'),v('designation')
            if not any((legacy,serial,desc)): continue
            if v('date sortie') or any(red(c) for c in r if c.value is not None): excluded+=1; continue
            dims=tuple(number(v(k)) for k in DIMS); weight=number(v('poids_kg'))
            error='' if legacy and desc and re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]*',serial) and norm(serial) not in ('sans','neant','unknown') and all(dims) and (not v('poids_kg') or weight is not None) else 'Reference, serie ou dimensions invalides'
            groups[serial].append(dict(n=n,legacy=legacy,desc=desc,dims=dims,weight=weight,project=v('nouvelle reference pymo') or v('reference pymo'),error=error))
    finally: wb.close()
    rows=[]; off=0
    while True:
        page=db('GET','articles','select=*&dossier=eq.'+quote(dossier,safe='')+'&order=article_no.asc&limit=200&offset='+str(off))
        if not isinstance(page,list): raise ValueError('Lecture base impossible')
        if not page: break
        rows+=page; off+=len(page)
    counts=Counter(refkey(i['legacy']) for items in groups.values() for i in items)
    stats=dict(articles_a_creer=0,articles_existants=0,articles_a_mettre_a_jour=0,articles_inchanges=0,articles_crees=0,articles_mis_a_jour=0,prepackings_a_creer=0,prepackings_existants=0,prepackings_crees=0,prepackings_a_mettre_a_jour=0,prepackings_mis_a_jour=0,volume_m3=0,errors=errors,details=[],groupes_valides=[],colonnes_reconnues=list(h)+list(dh),colonnes_ignorees=[],exclus=excluded)
    def patch(a,p):
        p=dict(p,updated_at=datetime.now().isoformat()); p['search_text']=search(dict(a,**p))
        if not db('PATCH','articles','esi_id=eq.'+quote(a['esi_id'],safe=''),p,prefer='return=representation'): raise ValueError('Ecriture non confirmee')
    for serial,items in groups.items():
        first=items[0]; n=first['n']; pref=dossier+'-'+serial
        if selected is not None and n!=selected: continue
        try:
            if any(i['error'] or counts[refkey(i['legacy'])]>1 for i in items) or len({i['dims'] for i in items})!=1 or len({i['weight'] for i in items if i['weight'] is not None})>1: raise ValueError('Groupe invalide : dimensions contradictoires, reference repetee ou champ manquant')
            found=[a for a in rows if public(a)['categorie_metier']!='ARTICLE' and text(a.get('reference')) in (serial,pref)]
            if len(found)>1: raise ValueError('Contenant ambigu')
            pre=found[0] if found else None
            if pre:
                if public(pre)['categorie_metier']!='PRE-PACKING' or norm(pre.get('client'))!='pymo' or norm(pre.get('statut_logistique'))=='sorti' or text(pre.get('ref_caisse')): raise ValueError('Contenant incompatible, sorti ou en Packing')
                pref=text(pre['reference'])
            elif db('GET','articles','select=esi_id&reference=eq.'+quote(pref,safe='')+'&type_objet=eq.CONTENANT&limit=1'): raise ValueError('Reference contenant deja utilisee')
            members=[]
            for i in items:
                candidates=[a for a in rows if public(a)['categorie_metier']=='ARTICLE' and norm(a.get('client'))=='pymo' and refkey(i['legacy']) in (refkey(a.get('reference')),refkey((a.get('raw_json') or {}).get('reference_esi_origine')))]
                if len(candidates)!=1 or norm(candidates[0].get('description'))!=norm(i['desc']): raise ValueError('Article non identifie avec certitude : '+i['legacy'])
                a=candidates[0]; pub=public(a)
                if norm(a.get('statut_logistique'))=='sorti' or text(a.get('ref_caisse')) or text(a.get('dernier_colis')) not in ('',pref) or text(pub.get('colis_esi')) not in ('',text((pre or {}).get('esi_id'))): raise ValueError('Article sorti ou liaison existante incompatible : '+a['esi_id'])
                delta,events=changes(a,{'projet':i['project']},public,metrics,actor)
                if text(a.get('dernier_colis'))!=pref or not pub.get('colis_esi'):
                    events=list(events)+[dict(date=datetime.now().isoformat(),field='dernier_colis',old=text(a.get('dernier_colis')),new=pref,actor=actor,source='Import PYMO')]
                    raw=dict(delta.get('raw_json') or a.get('raw_json') or {}); raw['article_change_history']=list((a.get('raw_json') or {}).get('article_change_history') or [])+events; delta.update(raw_json=raw,dernier_colis=pref)
                members.append((a,delta,events,i))
            vals=dict(zip(DIMS,first['dims'])); weight=next((i['weight'] for i in items if i['weight'] is not None),None)
            if weight is not None: vals['poids_kg']=weight
            pd,pe=changes(pre or {'raw_json':{}},vals,public,metrics,actor)
            stats['prepackings_existants' if pre else 'prepackings_a_creer']+=1
            if pre and pe: stats['prepackings_a_mettre_a_jour']+=1; stats['details'].append(dict(ligne=n,esi_id=pre['esi_id'],changes=pe))
            stats['articles_existants']+=len(members); stats['volume_m3']+=first['dims'][0]*first['dims'][1]*first['dims'][2]/1e6
            stats['groupes_valides'].append(n)
            for a,d,e,i in members:
                stats['articles_a_mettre_a_jour' if d else 'articles_inchanges']+=1
                if e: stats['details'].append(dict(ligne=i['n'],esi_id=a['esi_id'],changes=e))
            if not commit: continue
            if not pre:
                now=datetime.now().isoformat(); payload=dict(ticket_id=None,source_module='Import Excel inventaire',source_index=n,unit_index=1,dossier=dossier,client='PYMO',projet='',reference=pref,description='Pre-Packing',type_objet='CONTENANT',dernier_colis='',ref_caisse='',transporteur_ref='',lieu_stockage='',statut_logistique='Créé',created_at=now,updated_at=now,**pd)
                payload['search_text']=search(payload); pre=create(payload); stats['prepackings_crees']+=1
            elif pd: patch(pre,pd); pre=dict(pre,**pd); stats['prepackings_mis_a_jour']+=1
            raw=dict(pre.get('raw_json') or {}); extra=dict(raw.get('article_fields') or {}); ids=list(raw.get('article_esi_ids') or []); linked={x['esi_id']:x for x in raw.get('articles_lies') or [] if isinstance(x,dict) and x.get('esi_id')}
            for a,d,e,i in members:
                if d:
                    ar=dict(d.get('raw_json') or a.get('raw_json') or {}); af=dict(ar.get('article_fields') or {}); af.update(numero_colis=pref,colis_esi=pre['esi_id']); ar.update(article_fields=af,colis_actuel=pref); d.update(dernier_colis=pref,raw_json=ar); patch(a,d); stats['articles_mis_a_jour']+=1
                aid=a['esi_id']; ids=list(dict.fromkeys(ids+[aid])); linked[aid]=dict(esi_id=aid,reference=a.get('reference',''),description=a.get('description',''))
            extra.update(numero_colis=pref,articles_lies=', '.join(ids)); raw.update(article_fields=extra,article_esi_ids=ids,articles_lies=list(linked.values())); patch(pre,{'raw_json':raw})
        except Exception as e: errors.extend(dict(ligne=i['n'],error=str(e)) for i in items)
    stats['volume_m3']=round(stats['volume_m3'],6); return stats
