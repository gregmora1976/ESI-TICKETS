"""Listing projet : aucune migration, attribution permanente distincte du colisage."""
import math
from io import BytesIO
from datetime import datetime
from urllib.parse import quote
from flask import request, jsonify, render_template, send_file


def register_packing_listing(app, ns):
    db = ns['supabase_rest_request']
    public = ns['_article_row_to_public']
    def text(v): return ns['_as_text'](v).strip()
    def pages(table, query, order):
        offset = 0
        while True:
            rows = db('GET', table, query + f'&order={order}&limit=200&offset={offset}') or []
            yield from rows
            if len(rows) < 200: break
            offset += len(rows)
    def dimensions(values):
        try:
            nums = [float(text(v).replace(',', '.')) for v in values]
            return nums if all(math.isfinite(v) and v > 0 for v in nums) else None
        except (ValueError, TypeError): return None
    def dossier_rows(dossier):
        return list(pages('articles', 'select='+ns['_ARTICLE_DETAIL_SELECT']+'&dossier=eq.'+quote(dossier,safe=''), 'article_no.asc'))
    def summary(a):
        return {k:text(a.get(k)) for k in ('esi_id','reference','description','oeuvre_reference','oeuvre_titre','artiste')}
    def listing(dossier):
        rows = [public(r) for r in dossier_rows(dossier)]
        articles = {text(r['esi_id']):r for r in rows if r['categorie_metier']=='ARTICLE'}
        pre = {text(r['esi_id']):r for r in rows if r['categorie_metier']=='PRE-PACKING'}
        tickets = [ns['_ticket_from_db_row'](r) for r in pages('tickets','select=*&module=eq.'+quote('Fiche de caisse',safe='')+'&dossier=eq.'+quote(dossier,safe=''),'id.asc')]
        by_ticket = {text(r.get('ticket_id')):r for r in rows if r['categorie_metier']=='PACKING' and r.get('ticket_id')}
        by_ref = {text(r.get('reference')):r for r in rows if r['categorie_metier']=='PACKING'}
        used=set(); packs=[]
        def add(a,t=None,fiche=None):
            a=a or {}; t=t or {}; fiche=fiche or {}; raw=a.get('raw_json') or {}
            ref=text(a.get('reference')) or ns['_packing_reference'](dossier,t.get('ref'))
            if not ref:return
            esi=text(a.get('esi_id')); used.add(esi)
            external=not bool(t or a.get('ticket_id') or raw.get('source')=='packing_ticket')
            dims=dimensions([fiche.get(k) for k in ('longueur','largeur','hauteur')]) or dimensions([a.get(k) for k in ('longueur_cm','largeur_cm','hauteur_cm')])
            ids=set(raw.get('packing_project_article_ids') or [])
            ids.update(raw.get('packing_article_esi_ids') or [])
            ids.update(x['esi_id'] for x in ns['_packing_article_link_summaries'](t))
            preids=set(raw.get('packing_prepacking_esi_ids') or [])
            preids.update(text(x.get('esi_id') if isinstance(x,dict) else x) for x in t.get('prepackings_lies') or [])
            for p in pre.values():
                if text(p.get('ref_caisse'))==ref or text(p.get('esi_id')) in preids:
                    ids.update((p.get('raw_json') or {}).get('article_esi_ids') or [])
                    ids.update(i for i,r in articles.items() if text(r.get('dernier_colis'))==text(p.get('reference')))
            ids.update(i for i,r in articles.items() if text(r.get('ref_caisse'))==ref)
            packs.append(dict(esi_id=esi, reference=(text(raw.get('packing_external_reference')) or ref) if external else ref, origin='Externe' if external else 'ESI', original_reference=text(raw.get('packing_external_reference')) or (ref if external else ''), lender=text(raw.get('packing_lender')) or text(t.get('preteur')) or text(a.get('client')), dimensions=dims, volume=math.prod(dims)/1e6 if dims else None, location=text(a.get('lieu_stockage')) or text(fiche.get('localisation')), status=text(a.get('statut_logistique')) or text(t.get('status')), works=[summary(articles[i]) if i in articles else {'esi_id':i} for i in sorted(ids)], editable=bool(external and esi), assigned_ids=raw.get('packing_project_article_ids') or []))
        fiches={}
        for chunk in ns['_chunks']([text(t['id']) for t in tickets], 50):
            for f in pages('fiches','select=*&ticket_id=in.('+ns['_in_filter'](chunk)+')','ticket_id.asc'):
                fiches[text(f.get('ticket_id'))]=ns['_fiche_from_db_row'](f)
        for t in tickets:
            ref=ns['_packing_reference'](dossier,t.get('ref')); a=by_ticket.get(text(t.get('id'))) or by_ref.get(ref)
            if text(t.get('status')).casefold() in ('annulé','annule','annulée','annulee'):
                if a: used.add(text(a.get('esi_id')))
                continue
            add(a,t,fiches.get(text(t['id'])) or t.get('fiche'))
        for a in rows:
            if a['categorie_metier']=='PACKING' and text(a.get('esi_id')) not in used: add(a)
        # Latest scan event is authoritative for the Packing workflow only.
        events = pages('utilisateurs_esi_audit', 'select=date_evenement,details&evenement=eq.packing_operation_v1&details->>dossier=eq.'+quote(dossier,safe=''), 'date_evenement.desc')
        latest = {}
        for event in events:
            details = event.get('details') or {}
            if isinstance(details,dict): latest.setdefault(details.get('packing_id'),details)
        for pack in packs:
            e = latest.get(pack['esi_id'])
            pack['state'] = 'Non renseigné'
            pack['movement'] = 'Non renseignée'
            if e:
                pack['location'] = e.get('location') or e.get('position') or pack['location']
                pack['state'] = e.get('state') or 'Non renseigné'
                pack['movement'] = e.get('movement_status') or ('En transit' if e.get('action')=='load' else 'Sur place')
                pack['last_operation'] = e
        packs.sort(key=lambda p:p['reference'])
        return dict(dossier=dossier, identity=ns['_article_dossier_identity'](dossier), packs=packs, articles=[summary(a) for a in articles.values()], total=len(packs), volume=sum(p['volume'] or 0 for p in packs), missing=sum(p['volume'] is None for p in packs))
    def get_dossier(): return text(request.args.get('dossier'))
    @app.get('/gestion-packing')
    def packing_page(): return render_template('gestion_packing.html')
    @app.get('/api/packing-projet')
    def packing_list():
        dossier=get_dossier()
        if not dossier:return jsonify(error='N° dossier obligatoire'),400
        return jsonify(listing(dossier))
    @app.post('/api/packing-projet/externe')
    def packing_external():
        data=request.get_json(silent=True) or {}; dossier=text(data.get('dossier')); ref=text(data.get('reference')); lender=text(data.get('lender'))
        dims=dimensions(data.get('dimensions') or []) if isinstance(data.get('dimensions'),list) and len(data['dimensions'])==3 else None
        ids=data.get('article_ids',[])
        if not dossier or not ref or not dims or not isinstance(ids,list) or not all(isinstance(i,str) for i in ids):return jsonify(error='Dossier, référence et trois dimensions positives requis.'),400
        with ns['_ARTICLE_LOCK']:
            rows=dossier_rows(dossier); articles={text(r.get('esi_id')) for r in rows if public(r)['categorie_metier']=='ARTICLE'}
            if not set(ids)<=articles:return jsonify(error='Œuvre absente du dossier.'),400
            existing_id=text(data.get('esi_id')); existing=next((r for r in rows if text(r.get('esi_id'))==existing_id),None) if existing_id else None
            if existing_id and (not existing or public(existing)['categorie_metier']!='PACKING' or existing.get('ticket_id') or (existing.get('raw_json') or {}).get('source')=='packing_ticket'):return jsonify(error='Packing externe introuvable.'),404
            if any(public(r)['categorie_metier']=='PACKING' and text(r.get('esi_id'))!=existing_id and (text((r.get('raw_json') or {}).get('packing_external_reference')) or text(r.get('reference'))).casefold()==ref.casefold() for r in rows):return jsonify(error='Référence déjà enregistrée dans ce dossier.'),409
            ident=ns['_article_dossier_identity'](dossier); now=datetime.now().isoformat(); raw=dict((existing or {}).get('raw_json') or {}); extra=dict(raw.get('article_fields') or {})
            internal=text((existing or {}).get('reference')) or 'C-'+dossier+'-EXT-'+ns['uuid'].uuid4().hex[:10].upper()
            extra.update(categorie_metier='PACKING',packing_reference=internal,charge_projet=ident['charge_projet'])
            raw.update(source='packing_externe',packing_external_reference=ref,packing_lender=lender,packing_project_article_ids=sorted(set(ids)),article_fields=extra)
            payload=dict(reference=internal,description='Packing externe - '+ref,dossier=dossier,client=ident['client'],projet=ident['projet'],longueur_cm=str(dims[0]),largeur_cm=str(dims[1]),hauteur_cm=str(dims[2]),volume_m3=str(math.prod(dims)/1e6),surface_m2=str(dims[0]*dims[1]/1e4),updated_at=now,raw_json=raw)
            if not existing:
                payload.update(ticket_id=None,source_module='Création manuelle',source_index=None,unit_index=1,type_objet='CONTENANT',statut_logistique='Créé',created_at=now,lieu_stockage='')
            payload['search_text']=ns['_article_search_text']({**(existing or {}),**payload})
            if existing:
                saved=db('PATCH','articles','esi_id=eq.'+quote(existing_id,safe=''),payload,prefer='return=representation') or []
                if not saved:return jsonify(error='Enregistrement non confirmé'),409
                esi=existing_id
            else:
                esi=ns['_create_article_record'](payload)['esi_id']
        return jsonify(ok=True,esi_id=esi)
    @app.get('/api/packing-projet/export/<fmt>')
    def packing_export(fmt):
        dossier=get_dossier()
        if not dossier:return jsonify(error='N° dossier obligatoire'),400
        d=listing(dossier); headers=['Packing','Origine','Réf. origine','Prêteur','L ext. cm','l ext. cm','H ext. cm','Volume m³','Localisation','Œuvres attribuées']
        rows=[[p['reference'],p['origin'],p['original_reference'],p['lender'],*(p['dimensions'] or [None]*3),p['volume'],p['location'],', '.join(w['esi_id']+' '+w.get('reference','') for w in p['works'])] for p in d['packs']]
        note=f"{d['total']} caisses — {d['volume']:.3f} m³ renseignés — {d['missing']} sans dimensions"
        out=BytesIO()
        if fmt=='xlsx':
            from openpyxl import Workbook
            from openpyxl.styles import Font, PatternFill
            from openpyxl.utils import get_column_letter
            wb=Workbook(); ws=wb.active; ws.title='Packing'; ws.append(['Dossier '+dossier]); ws.append([note]); ws.append(headers)
            for row in rows:
                ws.append(row)
                for c in ws[ws.max_row]:
                    if isinstance(c.value,str):c.data_type='s'
            for c in ws[3]:c.font=Font(color='FFFFFF',bold=True);c.fill=PatternFill('solid',fgColor='183D59')
            for i,w in enumerate([28,12,24,30,13,13,13,14,25,65],1):ws.column_dimensions[get_column_letter(i)].width=w
            ws.freeze_panes='A4'; ws.auto_filter.ref=f'A3:J{max(3,ws.max_row)}'; wb.save(out); mime='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
        elif fmt=='pdf':
            from reportlab.platypus import SimpleDocTemplate, Paragraph, LongTable, TableStyle, Spacer
            from reportlab.lib.pagesizes import A4, landscape
            from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
            from reportlab.lib import colors
            from xml.sax.saxutils import escape
            styles=getSampleStyleSheet(); cell=ParagraphStyle('Cell',fontSize=7,leading=9); head=ParagraphStyle('Head',parent=cell,textColor=colors.white)
            def para(v,style=cell):return Paragraph(escape('' if v is None else str(v)),style)
            doc=SimpleDocTemplate(out,pagesize=landscape(A4),leftMargin=24,rightMargin=24,topMargin=24,bottomMargin=24)
            table=LongTable([[para(h,head) for h in headers]]+[[para(round(v,3) if isinstance(v,float) else v) for v in row] for row in rows],colWidths=[103,48,75,95,41,41,41,52,80,150],repeatRows=1)
            table.setStyle(TableStyle([('BACKGROUND',(0,0),(-1,0),colors.HexColor('#183D59')),('VALIGN',(0,0),(-1,-1),'TOP'),('ROWBACKGROUNDS',(0,1),(-1,-1),[colors.white,colors.HexColor('#F1F5F9')])]))
            doc.build([Paragraph(escape('ESI FINE ART — Listing Packing '+dossier),styles['Title']),Paragraph(escape(note),styles['Normal']),Spacer(1,12),table]); mime='application/pdf'
        else:return jsonify(error='Format inconnu'),404
        out.seek(0); return send_file(out,mimetype=mime,as_attachment=True,download_name='Packing-'+ns['safe_filename'](dossier)+'.'+fmt)
