"""Read-only reporting of confirmed packing operations."""
from datetime import datetime, timezone
from zoneinfo import ZoneInfo
from flask import abort, g, jsonify, render_template

from packing_operations import ACTIONS, EVENT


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
                events.append(dict(esi_id=str(e['packing_id']), dossier=str(e.get('dossier') or ''),
                    action=e['action'], label=ACTIONS[e['action']], operator=str(e.get('operator') or ''),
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
                    if a.get('categorie_metier') == 'PACKING':
                        articles[a['esi_id']] = dict(reference=a.get('reference_affichee') or a.get('reference') or a['esi_id'],
                            dossier=a.get('dossier') or '', client=a.get('client') or '', projet=a.get('projet') or '')
            for e in events:
                a = articles.get(e['esi_id'], {})
                e.update(reference=a.get('reference', e['esi_id']), client=a.get('client',''),
                         projet=a.get('projet',''), available=bool(a))
                e['dossier'] = e['dossier'] or a.get('dossier','')
            return jsonify(events=events, excluded=excluded), 200, {'Cache-Control': 'no-store'}
        except Exception:
            app.logger.exception('Reporting scans caisses indisponible')
            return jsonify(error='Impossible de charger l’historique complet. Réessayez.'), 503
