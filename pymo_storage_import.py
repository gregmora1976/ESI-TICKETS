"""Explicit legacy PYMO packaging update; never writes artwork measurements."""
from collections import defaultdict
from io import BytesIO
from datetime import datetime
from urllib.parse import quote
import re
import base64
from openpyxl import Workbook
from openpyxl import load_workbook
from article_excel_update import pymo_headers, headers, norm, refkey, changes
from article_prepacking_import import text, number, DIMS

IMPORT_VERSION = "PYMO-SERIES-R5"


def run(content, commit, db, public, create, search, metrics, dossier, actor, selected=None, update_existing=True, create_missing=False):
    if commit and selected is None: raise ValueError('Validation par groupe obligatoire')
    wb=load_workbook(BytesIO(content),data_only=True)
    groups=defaultdict(list); errors=[]; excluded=0
    try:
        it=wb.active.iter_rows(); first=[c.value for c in next(it,())]; h=pymo_headers(first)
        # Avoid collisions between historical identifiers and generic aliases.
        dh,_=headers([v if i not in h.values() else None for i,v in enumerate(first)])
        if not {'n de serie'}<=h.keys() or not set(DIMS)<=dh.keys(): raise ValueError('Colonnes historiques, numero de serie et dimensions Pre-packing requis')
        def red(c):
            return any(x is not None and x.type=='rgb' and str(x.rgb)[-6:].upper()=='FF0000' for x in (c.font.color,c.fill.fgColor))
        for n,r in enumerate(it,2):
            def v(k):
                i=(h|dh).get(k,-1); return text(r[i].value) if 0<=i<len(r) else ''
            legacy,serial,desc=v('reference esi'),v('n de serie'),v('designation')
            if not any((legacy,serial,desc,v('reference pymo'))): continue
            if v('date sortie') or any(red(c) for c in r if c.value is not None): excluded+=1; continue
            dims=tuple(number(v(k)) for k in DIMS); weight=number(v('poids_kg'))
            if not serial:
                if selected is None: errors.append(dict(ligne=n,error='Numero de serie absent : ligne ignoree'))
                continue
            if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]*',serial) or norm(serial) in ('sans','neant','unknown'):
                if selected is None: errors.append(dict(ligne=n,error='Numero de serie non exploitable : '+serial))
                continue
            invalid=[k for k in DIMS+('poids_kg',) if v(k) and number(v(k)) is None]
            error='Mesure invalide : '+', '.join(invalid) if invalid else ''
            groups[refkey(serial)].append(dict(n=n,serial=serial,legacy=legacy,desc=desc,dims=dims,weight=weight,project=v('nouvelle reference pymo') or v('reference pymo'),error=error))
    finally: wb.close()
    rows=[]; off=0
    while True:
        page=db('GET','articles','select=*&order=article_no.asc&limit=200&offset='+str(off))
        if not isinstance(page,list): raise ValueError('Lecture base impossible')
        if not page: break
        rows+=page; off+=len(page)
    all_rows=rows
    rows=[a for a in all_rows if norm(a.get('client'))=='pymo']
    all_pres=[a for a in all_rows if public(a)['categorie_metier']=='PRE-PACKING']
    pres=[a for a in all_pres if norm(a.get('client'))=='pymo']
    arts=[a for a in rows if public(a)['categorie_metier']=='ARTICLE']
    def linked_to(a,pre):
        pub=public(a); raw=pre.get('raw_json') or {}
        ids=set(raw.get('article_esi_ids') or [])
        ids.update(x.get('esi_id') for x in raw.get('articles_lies') or [] if isinstance(x,dict))
        link=text(pub.get('colis_esi')); ref=refkey(a.get('dernier_colis') or pub.get('numero_colis'))
        return link==text(pre.get('esi_id')) or text(a.get('esi_id')) in ids or (bool(ref) and ref==refkey(pre.get('reference')) and text(a.get('dossier'))==text(pre.get('dossier')))
    def relation_refs(a):
        pub=public(a); raw=a.get('raw_json') or {}
        return {refkey(v) for v in (a.get('dernier_colis'),pub.get('numero_colis'),raw.get('colis_actuel')) if text(v)}
    def candidates(serial):
        key=refkey(serial)
        direct=[p for p in pres if refkey(p.get('reference')) in {key,refkey(text(p.get('dossier'))+'-'+serial)}]
        matched_articles=[a for a in arts if key==refkey(a.get('reference'))]
        via=[p for p in all_pres if any(linked_to(a,p) or refkey(p.get('reference')) in relation_refs(a) or refkey(p.get('esi_id')) in relation_refs(a) for a in matched_articles)]
        combined={p['esi_id']:p for p in direct+via}
        return list(combined.values()),matched_articles
    resolutions={key:candidates(items[0]['serial']) for key,items in groups.items()}
    target_keys=defaultdict(set)
    for key,(found,_) in resolutions.items():
        for p in found: target_keys[p['esi_id']].add(key)
    stats=dict(import_version=IMPORT_VERSION, pymo_articles_lus=len(arts), pymo_prepackings_lus=len(pres), dossiers_pymo=sorted({text(a.get('dossier')) for a in rows}), series_article_trouvees=sum(bool(a) for _,a in resolutions.values()), series_prepacking_trouvees=sum(len(p)==1 for p,_ in resolutions.values()), lignes_avec_serie=sum(len(v) for v in groups.values()), articles_a_creer=0,articles_existants=0,articles_a_mettre_a_jour=0,articles_inchanges=0,articles_crees=0,articles_mis_a_jour=0,prepackings_a_creer=0,prepackings_existants=0,prepackings_crees=0,prepackings_a_mettre_a_jour=0,prepackings_mis_a_jour=0,volume_m3=0,errors=errors,details=[],groupes_valides=[],colonnes_reconnues=list(h)+list(dh),colonnes_ignorees=[],exclus=excluded)
    def patch(a,p):
        p=dict(p,updated_at=datetime.now().isoformat()); p['search_text']=search(dict(a,**p))
        if not db('PATCH','articles','esi_id=eq.'+quote(a['esi_id'],safe=''),p,prefer='return=representation'): raise ValueError('Ecriture non confirmee')
    for key,items in groups.items():
        first=items[0]; n=first['n']; serial=first['serial']; pref=dossier+'-'+serial
        if selected is not None and n!=selected: continue
        try:
            if any(i['error'] for i in items): raise ValueError(next(i['error'] for i in items if i['error']))
            vals={}
            for k,values in [(k,[i['dims'][j] for i in items]) for j,k in enumerate(DIMS)]+[('poids_kg',[i['weight'] for i in items])]:
                known={v for v in values if v is not None}
                if len(known)>1: raise ValueError('Mesures contradictoires pour '+serial+' : '+k)
                if known: vals[k]=known.pop()
            found,matched_articles=resolutions[key]
            if not found and create_missing:
                if len(matched_articles)!=1: raise ValueError('Creation impossible : article absent ou ambigu')
                a=matched_articles[0]; aid=text(a.get('esi_id')); pub=public(a); ar=a.get('raw_json') or {}
                ad=text(a.get('dossier')); pref=ad+'-'+serial
                if not ad or not aid or not all(k in vals for k in DIMS): raise ValueError('Creation impossible : dossier, identifiant et trois dimensions requis')
                if relation_refs(a) or text(pub.get('colis_esi')) or text(a.get('ref_caisse')) or text(ar.get('packing_actuel')) or text(pub.get('packing_reference')) or norm(a.get('statut_logistique'))=='sorti': raise ValueError('Article deja lie ou sorti : controle manuel')
                if any(refkey(r.get('reference')) in (refkey(pref),key) for r in all_rows if public(r)['categorie_metier']!='ARTICLE'): raise ValueError('Reference contenant deja utilisee : controle manuel')
                if any(a in aa and k!=key for k,(_,aa) in resolutions.items()): raise ValueError('Article vise par plusieurs series')
                # Project changes require a unique, consistent value; never write artwork dimensions.
                project_values={i['project'] for i in items if i['project']}
                if len({norm(v) for v in project_values})>1: raise ValueError('Projets contradictoires pour '+serial)
                adelta,aevents=changes(a,{'projet':next(iter(project_values),'')},public,metrics,actor)
                stats['prepackings_a_creer']+=1; stats['articles_existants']+=1; stats['articles_a_mettre_a_jour']+=1
                stats['groupes_valides'].append(n); stats['volume_m3']+=vals[DIMS[0]]*vals[DIMS[1]]*vals[DIMS[2]]/1e6
                stats['details'].append(dict(ligne=n,esi_id=aid,changes=[dict(field='Pre-packing',old='',new=pref)]+aevents))
                if commit:
                    now=datetime.now().isoformat(); volume,surface=metrics(*(vals[k] for k in DIMS))
                    payload=dict(ticket_id=None,source_module='Import Excel inventaire',source_index=n,unit_index=1,dossier=ad,client=a['client'],projet='',ref_caisse='',transporteur_ref='',lieu_stockage=text(a.get('lieu_stockage')),statut_logistique='Créé',created_at=now,updated_at=now,type_objet='CONTENANT',reference=pref,description='Pre-Packing',dernier_colis='',volume_m3=volume,surface_m2=surface,poids_kg=text(vals.get('poids_kg')),raw_json={'source':'import_inventaire','colis_ref':pref,'article_esi_ids':[aid],'articles_lies':[dict(esi_id=aid,reference=a.get('reference',''),description=a.get('description',''))],'article_fields':{'numero_colis':pref,'articles_lies':aid}})
                    payload.update({k:text(vals[k]) for k in DIMS}); payload['search_text']=search(payload)
                    pre=create(payload); stats['prepackings_crees']+=1
                    raw=dict(adelta.get('raw_json') or ar); extra=dict(raw.get('article_fields') or {}); extra.update(numero_colis=pref,colis_esi=pre['esi_id']); raw.update(article_fields=extra,colis_actuel=pref)
                    raw['article_change_history']=list(raw.get('article_change_history') or [])+[dict(date=now,field='dernier_colis',old='',new=pref,actor=actor,source='Import PYMO R5')]
                    patch(a,dict(adelta,dernier_colis=pref,raw_json=raw)); stats['articles_mis_a_jour']+=1
                continue
            if len(found)!=1: raise ValueError(('Pre-packing introuvable (aucune creation automatique) : ' if not found else 'Pre-packing ambigu : ')+serial)
            if not update_existing: continue
            pre=found[0]; pref=text(pre.get('reference')); pid=text(pre.get('esi_id'))
            if norm(pre.get('client'))!='pymo': raise ValueError('Pre-packing lie hors client PYMO : controle manuel requis')
            if len(target_keys[pid])>1: raise ValueError('Plusieurs series visent le meme Pre-packing : '+pref+' ; aucune modification')
            if norm(pre.get('statut_logistique'))=='sorti': raise ValueError('Pre-packing sorti : '+serial)
            raw=pre.get('raw_json') or {}; ids=set(raw.get('article_esi_ids') or [])
            ids.update(x.get('esi_id') for x in raw.get('articles_lies') or [] if isinstance(x,dict) and x.get('esi_id'))
            linked=[]
            for a in rows:
                if public(a)['categorie_metier']!='ARTICLE' or norm(a.get('client'))!='pymo': continue
                pub=public(a); aid=text(a.get('esi_id')); link=text(pub.get('colis_esi')); ref=refkey(a.get('dernier_colis') or pub.get('numero_colis'))
                if linked_to(a,pre) or refkey(pref) in relation_refs(a) or refkey(pid) in relation_refs(a):
                    if (link and link!=pid) or (relation_refs(a)-{refkey(pref),refkey(pid)}):
                        raise ValueError('Liaison contradictoire : '+aid)
                    if norm(a.get('statut_logistique'))!='sorti': linked.append(a)
            members=[]; projects={}
            for i in items:
                if not i['project']: continue
                candidates=[a for a in linked if (not i['legacy'] or refkey(i['legacy']) in (refkey(a.get('reference')),refkey((a.get('raw_json') or {}).get('reference_esi_origine')))) and (not i['desc'] or norm(a.get('description'))==norm(i['desc'])) and (not matched_articles or a in matched_articles)]
                if len(candidates)!=1:
                    errors.append(dict(ligne=i['n'],error='Projet non modifie : article lie absent ou ambigu pour '+serial)); continue
                a=candidates[0]; aid=a['esi_id']; previous=projects.get(aid)
                if previous and norm(previous[0])!=norm(i['project']): raise ValueError('Projets contradictoires pour '+aid)
                projects[aid]=(i['project'],a,i)
            for project,a,i in projects.values():
                delta,events=changes(a,{'projet':project},public,metrics,actor)
                members.append((a,delta,events,i))
            pd,pe=changes(pre,vals,public,metrics,actor)
            stats['prepackings_existants']+=1
            if pd:
                stats['prepackings_a_mettre_a_jour']+=1; stats['details'].append(dict(ligne=n,esi_id=pid,changes=pe))
            stats['articles_existants']+=len(members)
            dims=[number(pd.get(k,pre.get(k))) for k in DIMS]
            if all(dims): stats['volume_m3']+=dims[0]*dims[1]*dims[2]/1e6
            if pd or any(d for a,d,e,i in members): stats['groupes_valides'].append(n)
            for a,d,e,i in members:
                stats['articles_a_mettre_a_jour' if d else 'articles_inchanges']+=1
                if e: stats['details'].append(dict(ligne=i['n'],esi_id=a['esi_id'],changes=e))
            if not commit: continue
            if pd: patch(pre,pd); stats['prepackings_mis_a_jour']+=1
            for a,d,e,i in members:
                if d: patch(a,d); stats['articles_mis_a_jour']+=1
        except Exception as e: errors.extend(dict(ligne=i['n'],error=str(e)) for i in items)
    stats['volume_m3']=round(stats['volume_m3'],6)
    if not commit:
        report=Workbook(); ws=report.active; ws.title='Correspondances'
        ws.append(['Ligne','Numero de serie','Articles ESI','Pre-packings ESI','References Pre-packing','Clients Pre-packing','Dossiers Pre-packing','Dimensions Excel L/l/H','Dimensions actuelles L/l/H','Action / anomalie'])
        byline=defaultdict(list)
        for e in errors: byline[e['ligne']].append(e['error'])
        for key,items in groups.items():
            found,aa=resolutions[key]
            for i in items:
                n=i['n']; msg='; '.join(byline[n]) or (('Creation Pre-packing proposee' if not found else 'Modification proposee') if items[0]['n'] in stats['groupes_valides'] else 'Aucune modification')
                ws.append([n,i['serial'],', '.join(text(a.get('esi_id')) for a in aa),', '.join(text(a.get('esi_id')) for a in found),', '.join(text(a.get('reference')) for a in found),', '.join(text(a.get('client')) for a in found),', '.join(text(a.get('dossier')) for a in found),' / '.join(text(v) for v in i['dims']),'; '.join(' / '.join(text(a.get(k)) for k in DIMS) for a in found),msg])
        other=report.create_sheet('Anomalies'); other.append(['Ligne','Motif'])
        for e in errors: other.append([e['ligne'],e['error']])
        for sheet in report:
            sheet.freeze_panes='A2'; sheet.auto_filter.ref=sheet.dimensions
            for col in sheet.columns:
                from openpyxl.styles import Font
                col[0].font=Font(bold=True)
                sheet.column_dimensions[col[0].column_letter].width=min(85,max(16,max(len(str(c.value or '')) for c in col)+2))
                for c in col:
                    if c.data_type=='f': c.data_type='s'
        out=BytesIO(); report.save(out); stats['diagnostic_xlsx']=base64.b64encode(out.getvalue()).decode('ascii')
    return stats
