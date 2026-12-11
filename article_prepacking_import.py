"""Import inventaire articles + pre-packing, sans modification de schema."""
from collections import defaultdict
from datetime import datetime
from io import BytesIO
from urllib.parse import quote
import math
import re
from openpyxl import load_workbook
from article_excel_update import headers, changes, DB, EXTRA, norm, pymo_layout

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
        first=next(it,())
        if pymo_layout(first): raise ValueError("Inventaire historique PYMO : choisir le mode Articles pour mettre a jour les projets sans modifier les emballages.")
        h,ignored=headers(first)
        required=('dossier','client','reference','description','serial','longueur_cm','largeur_cm','hauteur_cm','poids_kg')
        if not all(k in h for k in required[:-1]):
            raise ValueError('Colonnes requises : '+', '.join(required[:-1]))
        idx=[h.get(k,-1) for k in required]
        for n,row in enumerate(it,2):
            vals=[text(row[i]) if 0<=i<len(row) else '' for i in idx]
            if not any(vals): continue
            dossier,client,ref,desc,serial,l,w,height,weight=vals
            key=(dossier,serial)
            item=dict(ligne=n,dossier=dossier,client=client,reference=ref,description=desc,serial=serial,dimensions=tuple(number(x) for x in (l,w,height)),weight=number(weight))
            item['fields']={k:text(row[i]) for k,i in h.items() if i<len(row) and k in (DB|EXTRA)-{'longueur_cm','largeur_cm','hauteur_cm','poids_kg','volume_m3','surface_m2','dossier','client','reference'} and text(row[i])}
            item['unsupported']=[k for k in ('ref_caisse','dernier_colis','type_colis') if k in h and h[k]<len(row) and text(row[h[k]])]
            item['esi_id']=text(row[h['esi_id']]) if 'esi_id' in h and h['esi_id']<len(row) else ''
            groups[key].append(item)
            seen[(dossier,client.casefold(),item['esi_id'].casefold() or ref.casefold())].append(item)
            if item['unsupported']:
                item['error']='Champs relation/type non importables automatiquement : '+', '.join(item['unsupported'])
            elif not all((dossier,client,ref,desc,serial)) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]*',serial) or serial.upper() in ('SANS','NEANT','UNKNOWN') or not all(item['dimensions']) or (weight and item['weight'] is None):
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
    return valid,errors,list(h),ignored

def run(content, commit, db, public, create, search, metrics, selected_group=None, actor=""):
    groups,errors,recognized,ignored=parse(content)
    stats=dict(articles_a_creer=0,articles_existants=0,prepackings_a_creer=0,prepackings_existants=0,articles_crees=0,prepackings_crees=0,volume_m3=0,errors=errors)
    plans=[]; cache={}
    if selected_group is not None:
        groups=[g for g in groups if g[0]['ligne']==selected_group]
        errors.clear()
    stats.update(groupes_valides=[],colonnes_reconnues=recognized,colonnes_ignorees=ignored,articles_a_mettre_a_jour=0,articles_inchanges=0,articles_mis_a_jour=0,details=[])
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
                candidates=[r for r in rows if public(r)['categorie_metier']=='ARTICLE' and norm(r.get('client'))==norm(client) and (text(r.get('esi_id')).casefold()==('esi-'+re.sub(r'^ESI[- ]?','',i['esi_id'],flags=re.I)).casefold() if i['esi_id'] else text(r.get('reference')).casefold()==ref.casefold())]
                if i['esi_id'] and not candidates: raise ValueError('N ESI introuvable dans ce dossier : '+i['esi_id'])
                if len(candidates)>1: raise ValueError('Article ambigu : '+ref)
                a=candidates[0] if candidates else None
                if a:
                    if text(a.get('client')).casefold()!=client.casefold(): raise ValueError('Article existant incompatible : '+ref)
                    if text(a.get('dernier_colis')) not in ('',pref) or text(a.get('ref_caisse')) or text(a.get('statut_logistique')).casefold()=='sorti': raise ValueError('Article deja affecte ou sorti : '+ref)
                if a:
                    delta,events=changes(a,i['fields'],public,metrics,actor)
                    i['delta']=delta; i['events']=events
                else:
                    changes({'raw_json':{}},i['fields'],public,metrics,actor)
                articles.append((i,a))
            stats['prepackings_existants' if pre else 'prepackings_a_creer']+=1
            stats['articles_existants']+=sum(a is not None for i,a in articles)
            for i,a in articles:
                if a:
                    changed=bool(i.get('events')) or text(a.get('dernier_colis'))!=pref
                    stats['articles_a_mettre_a_jour' if changed else 'articles_inchanges']+=1
                    if changed: stats['details'].append(dict(ligne=i['ligne'],esi_id=a['esi_id'],changes=i.get('events',[])+([dict(field='dernier_colis',old=text(a.get('dernier_colis')),new=pref)] if text(a.get('dernier_colis'))!=pref else [])))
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
                ar=dict((i.get('delta',{}).get('raw_json') or a.get('raw_json') or {})) if a else {'source':'import_inventaire','reference_esi_origine':i['reference']}
                af=dict(ar.get('article_fields') or {}); af.update(numero_colis=pref,colis_esi=pre['esi_id']); ar.update(article_fields=af,colis_actuel=pref)
                if a:
                    delta=dict(i.get('delta',{}))
                    if text(a.get('dernier_colis'))!=pref:
                        ar['article_change_history']=list(ar.get('article_change_history') or [])+[dict(date=now,field='dernier_colis',old=text(a.get('dernier_colis')),new=pref,actor=actor,source='Import Excel')]
                    if delta or text(a.get('dernier_colis'))!=pref:
                        delta.update(dernier_colis=pref,raw_json=ar); patch(a,delta); stats['articles_mis_a_jour']+=1
                else:
                    payload=dict(base,source_index=i['ligne'],type_objet='PRODUIT',reference=i['reference'],description=i['description'],dernier_colis=pref,longueur_cm='',largeur_cm='',hauteur_cm='',volume_m3='',surface_m2='',poids_kg='',raw_json=ar)
                    delta,_=changes(payload,i['fields'],public,metrics,actor); payload.update(delta)
                    payload['search_text']=search(payload); a=create(payload); stats['articles_crees']+=1
                if i.get('delta'): a=dict(a,**i['delta'])
                aid=a['esi_id']; members=list(dict.fromkeys(members+[aid])); linked[aid]=dict(esi_id=aid,reference=a.get('reference',''),description=a.get('description',''))
                extra.update(numero_colis=pref,articles_lies=', '.join(members)); raw.update(article_fields=extra,article_esi_ids=members,articles_lies=list(linked.values()))
                patch(pre,dict(raw_json=raw))
        except Exception as e:
            errors.append(dict(ligne=first['ligne'],error='Import partiel, relancer apres correction : '+str(e)))
    return stats
