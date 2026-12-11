"""Read-only storage report; count outermost known physical containers only."""
from collections import defaultdict
from io import BytesIO
from flask import abort, g, request, jsonify, render_template, send_file
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill
from article_prepacking_import import number, text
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
        result.append(dict(esi_id=aid,reference=text(a.get('reference_affichee') or a.get('reference')),dossier=text(a.get('dossier')),client=text(a.get('client')),projet=' / '.join(proj),lieu_stockage=location,categorie_metier=kind,dimensions=' × '.join(str(x or '—') for x in dims),volume=volume,surface=surface,poids=number(a.get('poids_kg')),state=state,issue=issues.get(aid,'')))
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
            wb=Workbook(); ws=wb.active; ws.title='Stockage'; keys=['esi_id','reference','dossier','client','projet','lieu_stockage','categorie_metier','dimensions','volume','surface','poids','state','issue']; ws.append(keys)
            for row in result:
                ws.append([row[k] for k in keys]);
                for c in ws[ws.max_row]:
                    if c.data_type=='f': c.data_type='s'
            for c in ws[1]: c.font=Font(bold=True,color='FFFFFF'); c.fill=PatternFill('solid',fgColor='174F79')
            ws.freeze_panes='A2'; ws.auto_filter.ref=ws.dimensions
            for col in ws.columns: ws.column_dimensions[col[0].column_letter].width=min(45,max(14,max(len(str(c.value or '')) for c in col)+2))
            out=BytesIO(); wb.save(out); out.seek(0); return send_file(out,as_attachment=True,download_name='Reporting_stockage.xlsx',mimetype='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
        options={k:sorted({text(a.get(k)) for a in rows if text(a.get(k))}) for k in filters}
        return jsonify(rows=result,options=options),200,{'Cache-Control':'no-store'}
