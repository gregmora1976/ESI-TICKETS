"""Read-only storage report; count outermost known physical containers only."""
from collections import defaultdict
from flask import abort, g, request, jsonify, render_template
from article_prepacking_import import number, text
from reporting_excel import workbook, sheet, download
from article_excel_update import norm


def calculate(rows, filters):
    by_id={text(a['esi_id']):a for a in rows}; refs=defaultdict(list)
    for a in rows:
        refs[(a.get('dossier'),text(a.get('reference')).casefold(),a['categorie_metier'])].append(a)
    parent={}; issues={}
    for aid,a in by_id.items():
        kind=a['categorie_metier']; targets=[]
        for field,cat in [('ref_caisse','PACKING'),('dernier_colis','PRE-PACKING')]:
            if kind=='PACKING' or (kind=='PRE-PACKING' and cat=='PRE-PACKING'): continue
            ref=text(a.get(field)); cid=text(a.get('colis_esi')) if cat=='PRE-PACKING' else ''
            if not ref and not cid: continue
            matches=refs[(a.get('dossier'),ref.casefold(),cat)] if ref else []
            if cid:
                match=by_id.get(cid)
                if match and match.get('dossier')==a.get('dossier') and match['categorie_metier']==cat and (not ref or match in matches): matches=[match]
                else: matches=[]
            if len(matches)!=1: issues[aid]='Liaison introuvable ou ambigue : '+(ref or cid); continue
            targets.append(matches[0]['esi_id'])
        if targets: parent[aid]=targets[0]
    def root(aid):
        seen=set(); cur=aid
        while cur in parent:
            if cur in seen: return None
            seen.add(cur); cur=parent[cur]
        if any(x in issues for x in seen|{cur}): return None
        return cur
    projects=defaultdict(set)
    for aid,a in by_id.items():
        r=root(aid)
        if r and norm(a.get('statut_logistique'))!='sorti' and text(a.get('projet')): projects[r].add(text(a['projet']))
    result=[]
    for aid,a in by_id.items():
        r=root(aid); kind=a['categorie_metier']; location=text(a.get('lieu_stockage')); status=norm(a.get('statut_logistique'))
        proj=sorted(projects.get(r,set())) if r==aid else [text(a.get('projet'))]
        if any(filters.get(k) and text(a.get(k))!=filters[k] for k in ('dossier','client','lieu_stockage','categorie_metier')): continue
        if filters.get('projet') and filters['projet'] not in proj: continue
        dims=[number(a.get(k)) for k in ('longueur_cm','largeur_cm','hauteur_cm')]; volume=dims[0]*dims[1]*dims[2]/1e6 if all(dims) else None; surface=dims[0]*dims[1]/1e4 if all(dims[:2]) else None
        if status=='sorti' or norm(location)=='sorti': state='Sorti'
        elif not r: state='Liaison a verifier'
        elif r!=aid: state='Inclus dans '+r
        elif status in ('receptionne','stocke','en stockage') and location: state='Stockage confirme'
        else: state='Presence a verifier'
        result.append(dict(esi_id=aid,reference=text(a.get('reference_affichee') or a.get('reference')),dossier=text(a.get('dossier')),client=text(a.get('client')),projet=' / '.join(proj),lieu_stockage=location,categorie_metier=kind,designation=text(a.get('description') or a.get('designation') or a.get('titre')),longueur=dims[0],largeur=dims[1],hauteur=dims[2],dimensions=' × '.join(str(x or '—') for x in dims),volume=volume,surface=surface,poids=number(a.get('poids_kg')),state=state,issue=issues.get(aid,'')))
    return result


def register_storage_reporting(app, ns):
    def admin():
        if (getattr(g,'esi_user',None) or {}).get('profil')!='ADMIN': abort(403)
    def data():
        return [ns['_article_row_to_public'](r) for r in ns['_reporting_paginated_rows']('articles','select=*&order=article_no.asc')]
    @app.get('/reporting/stockage')
    def reporting_storage():
        admin(); return render_template('reporting_stockage.html')
    @app.get('/api/reporting/stockage')
    def api_storage():
        admin(); rows=data(); filters={k:request.args.get(k,'') for k in ('dossier','client','projet','lieu_stockage','categorie_metier')}; result=calculate(rows,filters)
        if request.args.get('export')=='xlsx':
            wb=workbook()
            columns=[('esi_id','N° ESI'),('reference','Référence'),('categorie_metier','Type'),('client','Client'),('dossier','Dossier'),('projet','Projet / Expo'),('designation','Désignation'),('lieu_stockage','Stockage'),('longueur','Longueur (cm)'),('largeur','Largeur (cm)'),('hauteur','Hauteur (cm)'),('volume','Volume géométrique (m³)'),('surface','Surface géométrique (m²)'),('poids','Poids (kg)'),('state','Comptage / présence'),('volume_confirme','Volume confirmé (m³)'),('volume_verifier','Volume à vérifier (m³)'),('issue','Anomalie')]
            for row in result:
                row['volume_confirme']=row['volume'] if row['state']=='Stockage confirme' else None
                row['volume_verifier']=row['volume'] if row['state']=='Presence a verifier' else None
            sheet(wb,'Inventaire détaillé',columns,result)
            groups=defaultdict(list)
            for row in result:
                if row['state']!='Sorti': groups[(row['client'],row['dossier'],row['projet'])].append(row)
            def summary(key, items):
                return dict(client=key[0],dossier=key[1],projet=key[2],**{k:sum(r['categorie_metier']==k for r in items) for k in ('ARTICLE','PRE-PACKING','PACKING')},volume_confirme=sum(r['volume_confirme'] or 0 for r in items),volume_verifier=sum(r['volume_verifier'] or 0 for r in items),manquants=sum(r['volume'] is None for r in items))
            sc=[('client','Client'),('dossier','Dossier'),('projet','Projet / combinaison de projets'),('ARTICLE','Articles'),('PRE-PACKING','Pre-packings'),('PACKING','Packings'),('volume_confirme','Volume confirmé (m³)'),('volume_verifier','Volume à vérifier (m³)'),('manquants','Sans dimensions')]
            summaries=[summary(k,v) for k,v in sorted(groups.items())]
            summaries.append(summary(('TOTAL','',''),[r for r in result if r['state']!='Sorti']))
            sheet(wb,'Synthèse par projet',sc,summaries)
            anomalies=[]
            for row in result:
                if row['state']=='Sorti': continue
                problems=[row['issue']] if row['issue'] else []
                if row['state'] in ('Presence a verifier','Liaison a verifier'): problems.append(row['state'])
                if row['volume'] is None: problems.append('Dimensions manquantes')
                if not row['lieu_stockage']: problems.append('Emplacement non renseigné')
                if problems: anomalies.append(dict(row,issue=' / '.join(problems)))
            sheet(wb,'Anomalies',columns,anomalies)
            sheet(wb,'Filtres et règles',[('k','Paramètre'),('v','Valeur')],[{'k':k,'v':v or 'Tous'} for k,v in filters.items()]+[{'k':'Comptage','v':'Volumes retenus uniquement pour les contenants extérieurs, selon les mêmes règles que le reporting.'},{'k':'Projets mixtes','v':'Groupés par combinaison de projets pour éviter les doubles comptes.'},{'k':'Dimensions','v':'Une dimension manquante reste vide ; les totaux portent sur les volumes connus.'}])
            return download(wb,'Stockage')
        options={k:sorted({text(a.get(k)) for a in rows if text(a.get(k))}) for k in filters}
        return jsonify(rows=result,options=options),200,{'Cache-Control':'no-store'}
