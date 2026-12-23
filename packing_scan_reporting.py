"""Read-only reporting of confirmed packing operations."""
from datetime import datetime, timezone
from zoneinfo import ZoneInfo
from flask import abort, g, jsonify, render_template, request, send_file

from packing_operations import ACTIONS, EVENT, CONTAINER_CATEGORIES, action_labels, container_reference


def register_packing_scan_reporting(app, ns):
    def admin():
        if (getattr(g, 'esi_user', None) or {}).get('profil') != 'ADMIN':
            abort(403)

    @app.get('/reporting/scans-caisses')
    def reporting_packing_scans_page():
        admin()
        return render_template('reporting_packing_scans.html', actions=ACTIONS), 200, {'Cache-Control': 'no-store'}

    @app.get('/api/reporting/scans-caisses')
    def reporting_packing_scans_api():
        admin()
        try:
            # No cap: exhaust every audit page, even if the server applies a smaller limit.
            audit = ns['_reporting_paginated_rows']('utilisateurs_esi_audit',
                'select=date_evenement,details&evenement=eq.' + EVENT +
                '&order=date_evenement.desc,details->>id.asc')
            events = []
            seen = set()
            excluded = 0
            paris = ZoneInfo('Europe/Paris')
            for row in audit:
                e = row.get('details')
                if not isinstance(e, dict) or not e.get('packing_id') or e.get('action') not in ACTIONS:
                    excluded += 1
                    continue
                event_id = str(e.get('id') or '')
                if event_id and event_id in seen:
                    continue
                if event_id:
                    seen.add(event_id)
                stamp = e.get('at') or row.get('date_evenement')
                try:
                    dt = datetime.fromisoformat(str(stamp).replace('Z', '+00:00'))
                    if dt.tzinfo is None:
                        dt = dt.replace(tzinfo=timezone.utc)
                    local = dt.astimezone(paris)
                except (ValueError, TypeError):
                    excluded += 1
                    continue
                category = e.get('container_category') if e.get('container_category') in CONTAINER_CATEGORIES else 'PACKING'
                events.append(dict(esi_id=str(e['packing_id']), dossier=str(e.get('dossier') or ''),
                    category=category, reference=str(e.get('reference') or e['packing_id']),
                    action=e['action'], label=action_labels(category).get(e['action'], ACTIONS[e['action']]), operator=str(e.get('operator') or ''),
                    location=str(e.get('location') or e.get('position') or ''),
                    state=str(e.get('state') or ''), movement=str(e.get('movement_status') or ''),
                    at=dt.astimezone(timezone.utc).isoformat(), day=local.date().isoformat(),
                    display_date=local.strftime('%d/%m/%Y %H:%M:%S')))
            events.sort(key=lambda e: e['at'], reverse=True)
            ids = sorted({e['esi_id'] for e in events})
            articles = {}
            for chunk in ns['_chunks'](ids, 50):
                query = 'select=*&esi_id=in.(' + ns['_in_filter'](chunk) + ')&order=esi_id.asc'
                for row in ns['_reporting_paginated_rows']('articles', query):
                    a = ns['_article_row_to_public'](row)
                    if a.get('categorie_metier') in CONTAINER_CATEGORIES:
                        articles[a['esi_id']] = dict(reference=container_reference(a),
                            dossier=a.get('dossier') or '', client=a.get('client') or '', projet=a.get('projet') or '')
            for e in events:
                a = articles.get(e['esi_id'], {})
                e.update(reference=a.get('reference', e['reference']), client=a.get('client',''),
                         projet=a.get('projet',''), available=bool(a))
                e['dossier'] = e['dossier'] or a.get('dossier','')
            if request.args.get('export') == 'xlsx':
                from io import BytesIO
                from openpyxl import Workbook
                from openpyxl.styles import Font, PatternFill
                start, end = request.args.get('start',''), request.args.get('end','')
                if start and end and start > end:
                    return jsonify(error='Période invalide.'), 400
                filters = {k: request.args.get(k,'') for k in ('dossier','operator','action','category')}
                search = request.args.get('search','').strip().casefold()
                rows = [e for e in events if (not start or e['day'] >= start) and (not end or e['day'] <= end)
                        and all(not val or e[key] == val for key,val in filters.items())
                        and (not search or search in ' '.join(str(e[k]) for k in ('esi_id','reference','dossier','client','projet')).casefold())]
                wb=Workbook(); ws=wb.active; ws.title='Scans contenants'
                columns = [('category','Catégorie'),('reference','Référence'),('esi_id','N° ESI'),('dossier','Dossier'),
                           ('client','Client'),('projet','Projet'),('label','Opération'),('display_date','Date et heure'),
                           ('operator','Opérateur'),('location','Lieu déclaré'),('state','État'),('movement','Mouvement')]
                ws.append([label for _,label in columns])
                for cell in ws[1]:
                    cell.fill=PatternFill('solid',fgColor='183D59');cell.font=Font(color='FFFFFF',bold=True)
                for row_no,event in enumerate(rows,2):
                    for col_no,(key,_) in enumerate(columns,1):
                        cell=ws.cell(row=row_no,column=col_no,value=str(event.get(key) or ''))
                        # Prevent a reference or name beginning with "=" becoming an Excel formula.
                        cell.data_type='s'
                ws.freeze_panes='A2'; ws.auto_filter.ref=ws.dimensions
                for cell,width in zip(ws[1],[17,25,16,16,28,30,30,23,24,28,16,16]):
                    ws.column_dimensions[cell.column_letter].width=width
                out=BytesIO();wb.save(out);out.seek(0)
                return send_file(out,mimetype='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
                                 as_attachment=True,download_name='Scans-Packing-Pre-packing.xlsx')
            return jsonify(events=events, excluded=excluded), 200, {'Cache-Control': 'no-store'}
        except Exception:
            app.logger.exception('Reporting scans caisses indisponible')
            return jsonify(error='Impossible de charger l’historique complet. Réessayez.'), 503
