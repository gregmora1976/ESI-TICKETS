"""Import inventaire articles + pre-packing, sans modification de schema."""
from collections import defaultdict
from datetime import datetime
from io import BytesIO
from urllib.parse import quote
import math
import re
from openpyxl import load_workbook

HEADERS = ('DOSSIER','CLIENT','REFERENCE_ESI','DESIGNATION','NUMERO_PREPACKING','LONGUEUR_CM','LARGEUR_CM','HAUTEUR_CM','POIDS_KG')
DIMS = ('longueur_cm','largeur_cm','hauteur_cm')

def text(v):
    if v is None: return ''
    if isinstance(v,float) and v.is_integer(): return str(int(v))
    return str(v).strip()

def number(v):
    try:
        x=float(text(v).replace(',','.'))
        return x if math.isfinite(x) and x>0 else None
    except (ValueError,TypeError): return None

def parse(content):
    groups=defaultdict(list); errors=[]; seen=defaultdict(list)
    wb=load_workbook(BytesIO(content),read_only=True,data_only=True)
    try:
        ws=wb.active; ws.reset_dimensions(); it=ws.iter_rows(values_only=True)
        header=[text(v).upper() for v in next(it,())]
        if any(header.count(k)!=1 for k in HEADERS):
            raise ValueError('Colonnes attendues : '+', '.join(HEADERS))
        idx=[header.index(k) for k in HEADERS]
        for n,row in enumerate(it,2):
            vals=[text(row[i]) if i<len(row) else '' for i in idx]
            if not any(vals): continue
            dossier,client,ref,desc,serial,l,w,h,weight=vals
            key=(dossier,serial)
            item=dict(ligne=n,dossier=dossier,client=client,reference=ref,description=desc,serial=serial,dimensions=tuple(number(x) for x in (l,w,h)),weight=number(weight))
            groups[key].append(item)
            seen[(client.casefold(),ref.casefold())].append(item)
            if not all((dossier,client,ref,desc,serial)) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]*',serial) or serial.upper() in ('SANS','NEANT','UNKNOWN') or not all(item['dimensions']) or (weight and item['weight'] is None):
                item['error']='Dossier, client, reference, designation, numero Pre-packing unique et dimensions positives requis ; poids facultatif mais positif.'
    finally: wb.close()
    for items in seen.values():
        if len(items)>1:
            for i in items: i['error']='Reference article repetee dans le fichier.'
    valid=[]
    for (dossier,serial),items in groups.items():
        if any(i.get('error') for i in items) or len({i['dimensions'] for i in items})>1 or len({i['client'].casefold() for i in items})>1 or len({i['weight'] for i in items if i['weight'] is not None})>1:
            for i in items: errors.append({'ligne':i['ligne'],'error':i.get('error') or 'Pre-packing '+serial+' : informations incoherentes ou autre ligne invalide.'})
        else: valid.append(items)
    return valid,errors

def run(content, commit, db, public, create, search, metrics, selected_group=None):
    groups,errors=parse(content)
    stats=dict(articles_a_creer=0,articles_existants=0,prepackings_a_creer=0,prepackings_existants=0,articles_crees=0,prepackings_crees=0,volume_m3=0,errors=errors)
    plans=[]; cache={}
    if selected_group is not None:
        groups=[g for g in groups if g[0]['ligne']==selected_group]
        errors.clear()
    stats['groupes_valides']=[]
    def lookup(query): return db('GET','articles',query) or []
    def eq(s): return quote(s,safe='')
    for items in groups:
        first=items[0]; dossier=first['dossier']; serial=first['serial']; client=first['client']; dims=first['dimensions']; weight=next((i['weight'] for i in items if i['weight'] is not None),None)
        # Le QR historique identifie le colis par sa reference globale.
        pref=dossier+'-'+serial
        try:
            if dossier not in cache:
                rows=[]; offset=0
                while True:
                    part=lookup('select=*&dossier=eq.'+eq(dossier)+'&order=article_no.asc&limit=200&offset='+str(offset))
                    rows.extend(part)
                    if len(part)<200: break
                    offset+=len(part)
                cache[dossier]=rows
            rows=cache[dossier]
            containers=[r for r in rows if text(r.get('reference')) in (pref,serial) and public(r)['categorie_metier']!='ARTICLE']
            if len(containers)>1: raise ValueError('Plusieurs contenants correspondent au numero '+serial)
            pre=containers[0] if containers else None
            if pre:
                if public(pre)['categorie_metier']!='PRE-PACKING' or text(pre.get('client')).casefold() not in ('',client.casefold()): raise ValueError('Contenant existant incompatible')
                if tuple(number(pre.get(k)) for k in DIMS)!=dims: raise ValueError('Dimensions du Pre-packing existant differentes')
                if weight is not None and number(pre.get('poids_kg')) not in (None,weight): raise ValueError('Poids du Pre-packing existant different')
                if text(pre.get('ref_caisse')) or text(pre.get('statut_logistique')).casefold()=='sorti': raise ValueError('Pre-packing deja en Packing ou sorti')
                pref=text(pre.get('reference'))
            if not pre and lookup('select=esi_id&reference=eq.'+eq(pref)+'&type_objet=eq.CONTENANT&limit=1'): raise ValueError('Reference Pre-packing deja utilisee ailleurs')
            articles=[]
            for i in items:
                ref=i['reference']; refnum=re.sub(r'^ESI[- ]?','',ref,flags=re.I)
                candidates=[r for r in rows if public(r)['categorie_metier']=='ARTICLE' and (text(r.get('reference')).casefold()==ref.casefold() or text(r.get('esi_id')).casefold() in ('esi-'+refnum.casefold(),'esi'+refnum.casefold()))]
                if len(candidates)>1: raise ValueError('Article ambigu : '+ref)
                a=candidates[0] if candidates else None
                if a:
                    if text(a.get('client')).casefold()!=client.casefold() or ' '.join(text(a.get('description')).casefold().split())!=' '.join(i['description'].casefold().split()): raise ValueError('Article existant incompatible : '+ref)
                    if text(a.get('dernier_colis')) not in ('',pref) or text(a.get('ref_caisse')) or text(a.get('statut_logistique')).casefold()=='sorti': raise ValueError('Article deja affecte ou sorti : '+ref)
                articles.append((i,a))
            stats['prepackings_existants' if pre else 'prepackings_a_creer']+=1
            stats['articles_existants']+=sum(a is not None for i,a in articles)
            stats['articles_a_creer']+=sum(a is None for i,a in articles)
            stats['volume_m3']+=math.prod(dims)/1e6
            plans.append((first,items,pre,pref,articles,weight))
            stats['groupes_valides'].append(first['ligne'])
        except Exception as e:
            for i in items: errors.append(dict(ligne=i['ligne'],error=str(e)))
    stats['volume_m3']=round(stats['volume_m3'],6)
    if not commit: return stats
    def patch(row,changes):
        changes['updated_at']=datetime.now().isoformat(); changes['search_text']=search(dict(row,**changes))
        result=db('PATCH','articles','esi_id=eq.'+eq(row['esi_id']),changes,prefer='return=representation')
        if not result: raise RuntimeError('Modification non confirmee')
    for first,items,pre,pref,articles,weight in plans:
        try:
            now=datetime.now().isoformat(); dossier=first['dossier']; client=first['client']; dims=first['dimensions']
            base=dict(ticket_id=None,source_module='Import Excel inventaire',source_index=first['ligne'],unit_index=1,dossier=dossier,client=client,projet='',ref_caisse='',transporteur_ref='',lieu_stockage='',statut_logistique='Créé',created_at=now,updated_at=now)
            if not pre:
                volume,surface=metrics(*dims)
                payload=dict(base,type_objet='CONTENANT',reference=pref,description='Pre-Packing',dernier_colis='',longueur_cm=str(dims[0]),largeur_cm=str(dims[1]),hauteur_cm=str(dims[2]),volume_m3=volume,surface_m2=surface,poids_kg=text(weight),raw_json={'source':'import_inventaire','colis_ref':pref,'article_esi_ids':[],'articles_lies':[],'article_fields':{'numero_colis':pref}})
                payload['search_text']=search(payload); pre=create(payload); stats['prepackings_crees']+=1
            raw=dict(pre.get('raw_json') or {}); extra=dict(raw.get('article_fields') or {})
            members=list(raw.get('article_esi_ids') or []); linked={x['esi_id']:x for x in raw.get('articles_lies') or [] if isinstance(x,dict) and x.get('esi_id')}
            for i,a in articles:
                ar=dict(a.get('raw_json') or {}) if a else {'source':'import_inventaire','reference_esi_origine':i['reference']}
                af=dict(ar.get('article_fields') or {}); af.update(numero_colis=pref,colis_esi=pre['esi_id']); ar.update(article_fields=af,colis_actuel=pref)
                if a: patch(a,dict(dernier_colis=pref,raw_json=ar))
                else:
                    payload=dict(base,source_index=i['ligne'],type_objet='PRODUIT',reference=i['reference'],description=i['description'],dernier_colis=pref,longueur_cm='',largeur_cm='',hauteur_cm='',volume_m3='',surface_m2='',poids_kg='',raw_json=ar)
                    payload['search_text']=search(payload); a=create(payload); stats['articles_crees']+=1
                aid=a['esi_id']; members=list(dict.fromkeys(members+[aid])); linked[aid]=dict(esi_id=aid,reference=a.get('reference',''),description=a.get('description',''))
                extra.update(numero_colis=pref,articles_lies=', '.join(members)); raw.update(article_fields=extra,article_esi_ids=members,articles_lies=list(linked.values()))
                patch(pre,dict(raw_json=raw))
        except Exception as e:
            errors.append(dict(ligne=first['ligne'],error='Import partiel, relancer apres correction : '+str(e)))
    return stats
