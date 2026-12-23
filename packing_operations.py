"""Restricted scan workflow. Append-only operations in existing audit table, isolated from article edits."""
from datetime import datetime, timezone
from urllib.parse import quote, urlsplit, unquote, parse_qs
import re, uuid, hmac
from flask import request, session, g, jsonify, render_template, abort, url_for, send_file, make_response

ACTIONS = {'supplier':'Réception caisse fournisseur','load':'Chargement pour opération','pack':'Emballage réalisé','deliver':'Livraison sur site','unpack':'Déballage réalisé','empty':'Réception caisse vide','full':'Réception caisse pleine','vault':'Mise au coffre ESI'}
LOCATIONS = set(ACTIONS)
EVENT = 'packing_operation_v1'
CONTAINER_CATEGORIES = ('PACKING', 'PRE-PACKING')
PREPACKING_ACTION_LABELS = {
    **ACTIONS, 'empty': 'Réception Pre-packing vide', 'full': 'Réception Pre-packing plein',
}

def container_reference(a):
    if a.get('categorie_metier') == 'PRE-PACKING':
        return a.get('numero_colis') or a.get('reference') or a.get('dernier_colis') or a['esi_id']
    return a.get('reference_affichee') or a.get('reference') or a['esi_id']

def action_labels(category):
    if category == 'PRE-PACKING':
        return {key: label for key, label in PREPACKING_ACTION_LABELS.items() if key != 'supplier'}
    return dict(ACTIONS)

def find_container_reference(db, public, value, category=None, dossier=None, technical=False):
    # Match an exact reference without guessing when two records share it.
    value = str(value or '').strip()
    if not value or len(value) > 200 or any(ord(c) < 32 for c in value):
        return None
    fields = ('reference',) if technical else ('reference', 'raw_json->>packing_external_reference',
                                               'raw_json->article_fields->>numero_colis', 'raw_json->>colis_ref')
    if category == 'PACKING' and not technical:
        fields = fields[:2]
    if category == 'PRE-PACKING' and not technical:
        fields = (fields[0], *fields[2:])
    found = {}
    for field in fields:
        query = 'select=*&type_objet=eq.CONTENANT&' + field + '=eq.' + quote(value, safe='')
        if dossier:
            query += '&dossier=eq.' + quote(str(dossier), safe='')
        rows = db('GET', 'articles', query + '&limit=100') or []
        if len(rows) >= 100:
            raise ValueError('Référence non unique. Utilisez le N° ESI du contenant.')
        for row in rows:
            a = public(row)
            cat = a.get('categorie_metier')
            if cat not in CONTAINER_CATEGORIES or (category and cat != category):
                continue
            # A technical relation must match the canonical reference, not an external alias.
            if value == a.get('reference') or (not technical and value == container_reference(a)):
                found[a['esi_id']] = a
    if len(found) > 1:
        raise ValueError('Plusieurs contenants portent cette référence. Utilisez le N° ESI.')
    return next(iter(found.values()), None)


def packing_state(action, previous=None):
    if action in ('supplier','unpack','empty'): return 'Vide'
    if action in ('pack','full'): return 'Pleine'
    return previous if previous in ('Vide','Pleine') else 'Non renseigné'


def next_packing_action(history):
    if not history:
        return ''
    last = history[0]
    action = last.get('action')
    if action == 'deliver':
        state = last.get('state')
        if state not in ('Vide', 'Pleine'):
            for event in history[1:]:
                state = packing_state(event.get('action'), event.get('state'))
                if state in ('Vide', 'Pleine'):
                    break
        return {'Vide': 'pack', 'Pleine': 'unpack'}.get(state, '')
    return {'supplier':'load', 'load':'deliver', 'pack':'load',
            'unpack':'load', 'empty':'load', 'full':'vault', 'vault':'load'}.get(action, '')


def register_packing_operations(app, ns):
    db=ns['supabase_rest_request']; public=ns['_article_row_to_public']
    def user():
        u=getattr(g,'esi_user',None)
        if not u or u.get('profil') not in ('OPERATEUR','ADMIN','GESTIONNAIRE','DEMANDEUR'): abort(403)
        return u
    def csrf():
        token=session.get('esi_csrf')
        if not token or not hmac.compare_digest(token,request.headers.get('X-ESI-CSRF','')): abort(403, description='Session de sécurité à renouveler')
    def identify_required():
        user()
        if not session.get('packing_operator'): abort(403, description='Identification opérateur requise')
    def getpack(value, allow_reference=False):
        value = str(value or '').strip()
        if not value or len(value) > 1000:
            return None
        if value.startswith(('https://', 'http://')):
            if not allow_reference:
                return None
            try:
                parsed = urlsplit(value)
                path = parsed.path
                supplied = parse_qs(parsed.query).get('k', [''])[0]
            except ValueError:
                return None
            if path.startswith('/article/'):
                value = unquote(path[len('/article/'):])
                if not supplied or not hmac.compare_digest(supplied.encode(), ns['_article_qr_token'](value).encode()):
                    return None
                allow_reference = False
            elif path.startswith(('/pre-packing/', '/colis/')):
                ref = unquote(path.split('/', 2)[2])
                if not supplied or not hmac.compare_digest(supplied.encode(), ns['_colis_qr_token'](ref).encode()):
                    return None
                return find_container_reference(db, public, ref, category='PRE-PACKING')
            else:
                return None
        if re.fullmatch(r'ESI-?\d+', value, re.I):
            value = 'ESI-' + value.upper().removeprefix('ESI').lstrip('-')
            rows = db('GET', 'articles', 'select=*&esi_id=eq.' + quote(value, safe='') + '&limit=1') or []
            if rows:
                a = public(rows[0])
                return a if a.get('categorie_metier') in CONTAINER_CATEGORIES else None
        if not allow_reference:
            return None
        return find_container_reference(db, public, value)
    def history(esi):
        rows=db('GET','utilisateurs_esi_audit','select=date_evenement,details&evenement=eq.'+EVENT+'&details->>packing_id=eq.'+quote(esi,safe='')+'&order=date_evenement.desc&limit=100') or []
        events = [dict(r['details'], at=r['details'].get('at') or r.get('date_evenement')) for r in rows if isinstance(r.get('details'),dict)]
        def stamp(event):
            try:
                dt = datetime.fromisoformat(str(event.get('at')).replace('Z', '+00:00'))
                return (dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)).timestamp()
            except (ValueError, TypeError, OverflowError):
                return float('-inf')
        events.sort(key=stamp, reverse=True)
        state = None
        for event in reversed(events):
            state = packing_state(event.get('action'), event.get('state') if event.get('state') in ('Vide','Pleine') else state)
            event['state'] = state
        return events
    def parent_situation(a):
        if a.get('categorie_metier') != 'PRE-PACKING' or not a.get('ref_caisse'):
            return None
        ref = str(a['ref_caisse']).strip()
        if not ref:
            return None
        try:
            parent = None
            dossier = a.get('dossier')
            if dossier:
                # The canonical link is preferred. Historical dossier-number refs
                # may predate the C- prefix; accept only a unique same-dossier match.
                parent = find_container_reference(db, public, ref, category='PACKING', dossier=dossier, technical=True)
                if not parent:
                    candidates = {ns['_packing_reference'](dossier, ref), ns['_legacy_packing_reference'](dossier, ref)} - {ref, ''}
                    matches = {}
                    for candidate in candidates:
                        match = find_container_reference(db, public, candidate, category='PACKING', dossier=dossier, technical=True)
                        if match:
                            matches[match['esi_id']] = match
                    if len(matches) == 1:
                        parent = next(iter(matches.values()))
        except ValueError:
            parent = None
        if not parent:
            return dict(reference=ref, resolved=False)
        last = next(iter(history(parent['esi_id'])), {})
        return dict(reference=container_reference(parent), esi_id=parent['esi_id'], resolved=True,
                    location=last.get('location') or last.get('position') or parent.get('lieu_stockage') or '',
                    movement=last.get('movement_status') or ('En transit' if last.get('action')=='load' else 'Sur place' if last else ''),
                    operation=last.get('label') or '', at=last.get('at') or '', from_scan=bool(last))

    def sync_supplier_receipt(a, event):
        # Only the exact linked ticket may be updated; never infer a ticket from a reference.
        tid=str(a.get('ticket_id') or '').strip()
        if not tid:
            return 'Caisse sans fiche Packing : réception hors planning.'
        t=ns['load_ticket'](tid)
        if not t or t.get('module')!='Fiche de caisse' or str(t.get('dossier') or '')!=str(a.get('dossier') or ''):
            raise ValueError('Fiche Packing liée introuvable ou incohérente. Contactez le coordinateur.')
        f=dict(t.get('fiche') or {})
        if not f: raise ValueError('Fiche Packing manquante. Contactez le coordinateur.')
        r=dict(t.get('reception') or {})
        if ns['_is_caisse_receptionnee'](t):
            # Keep original receipt and BL. A retry of our own partial write can repair the article.
            if r.get('mode')=='scan_operateur' and r.get('packing_id')==a['esi_id'] and r.get('operation_id')==event['id']:
                ns['_ensure_packing_article_record'](t)
                return ''
            return 'Planning déjà réceptionné : réception initiale et BL conservés.'
        f['localisation']=event['location']; t['fiche']=f
        r.update(receptionnee=True,receptionnee_le=event['at'],localisation=event['location'],mode='scan_operateur',operator=event['operator'],packing_id=a['esi_id'],operation_id=event['id'])
        t['reception']=r; t['updatedAt']=datetime.now(timezone.utc).isoformat()
        q='ticket_id=eq.'+quote(tid,safe='')
        db('PATCH','fiches',q,{'localisation':event['location']},prefer='return=minimal')
        db('PATCH','tickets','id=eq.'+quote(tid,safe=''),{'updated_at':t['updatedAt'],'raw_json':t},prefer='return=minimal')
        ns['_ensure_packing_article_record'](t)
        return ''

    @app.get('/operateur')
    def packing_operator_page():
        user(); response = make_response(render_template('packing_operator.html',csrf=session.get('esi_csrf'),operator=session.get('packing_operator',''),actions=ACTIONS, account_id=str(user()['id']), can_return=user()['profil'] != 'OPERATEUR'))
        response.headers['Cache-Control'] = 'no-store, no-cache, must-revalidate, max-age=0'
        return response
    @app.post('/api/operateur/identify')
    def packing_operator_identify():
        user();csrf();d=request.get_json(silent=True) or {}
        if d.get('clear') is True:
            session.pop('packing_operator',None);return jsonify(ok=True)
        first=str(d.get('prenom') or '').strip();last=str(d.get('nom') or '').strip()
        if not first or not last or len(first)>100 or len(last)>100:return jsonify(error='Nom et prénom obligatoires (100 caractères maximum).'),400
        session['packing_operator']=first+' '+last;return jsonify(ok=True,operator=session['packing_operator'])
    @app.post('/api/operateur/lookup')
    def packing_operator_lookup():
        identify_required();csrf();d=request.get_json(silent=True) or {}
        try: a=getpack(d.get('code'),allow_reference=True)
        except ValueError as exc: return jsonify(error=str(exc)),409
        if not a:
            return jsonify(error='Packing ou Pre-packing introuvable. Vérifiez le N° ESI, la référence ou le QR code.'),404
        category = a['categorie_metier']
        raw = a.get('raw_json') or {}
        works = []
        if category == 'PRE-PACKING':
            # Only current relations, not snapshots of old receptions.
            ref = container_reference(a)
            if ref and a.get('dossier'):
                for w in ns['_colis_articles'](ref):
                    if (w.get('categorie_metier') == 'ARTICLE' and w.get('dossier') == a.get('dossier')
                            and (not w.get('colis_esi') or w.get('colis_esi') == a['esi_id'])):
                        works.append({k:w.get(k,'') for k in ('esi_id','reference','oeuvre_reference','oeuvre_titre','artiste','description')})
        else:
            ids = set(raw.get('packing_project_article_ids') or []) | set(raw.get('packing_article_esi_ids') or [])
            if a.get('ticket_id'):
                t = ns['load_ticket'](a['ticket_id']) or {}
                ids.update(x['esi_id'] for x in ns['_packing_article_link_summaries'](t))
            for chunk in ns['_chunks'](sorted(ids),50):
                for row in db('GET','articles','select=*&esi_id=in.('+ns['_in_filter'](chunk)+')') or []:
                    w=public(row)
                    if w['categorie_metier']=='ARTICLE' and w.get('dossier')==a.get('dossier'):
                        works.append({k:w.get(k,'') for k in ('esi_id','reference','oeuvre_reference','oeuvre_titre','artiste','description')})
        events=history(a['esi_id'])
        return jsonify(packing={**{k:a.get(k,'') for k in ('esi_id','reference','dossier','projet','longueur_cm','largeur_cm','hauteur_cm')},
                               'reference':container_reference(a), 'category':category,
                               'identity_url':url_for('article_public_page',esi_id=a['esi_id'],k=ns['_article_qr_token'](a['esi_id']),vue='identite')},
                       works=works,history=events[:10],next_action=next_packing_action(events),
                       action_labels=action_labels(category),parent=parent_situation(a),workflow_version="R4")
    @app.post('/api/operateur/action')
    def packing_operator_action():
        identify_required();csrf();d=request.get_json(silent=True) or {};a=getpack(d.get('esi_id'));action=d.get('action');location=str(d.get('location') or '').strip()
        if not a or not isinstance(action, str) or action not in action_labels(a['categorie_metier']) or len(location)>200 or (action in LOCATIONS and not location):
            return jsonify(error='Contenant, opération ou lieu invalide. La réception fournisseur est réservée aux Packings.'),400
        with ns['_ARTICLE_LOCK']:
            previous=history(a['esi_id']); last=previous[0] if previous else {}
            if action=='supplier' and any(e.get('action')=='supplier' for e in previous):
                return jsonify(error='Réception fournisseur déjà enregistrée. Consultez l’historique.'),409
            if last.get('action')==action and last.get('location')==location:return jsonify(error='Cette opération est déjà la dernière enregistrée.'),409
            event=dict(id=str(uuid.uuid4()),packing_id=a['esi_id'],container_category=a['categorie_metier'],reference=container_reference(a),dossier=a.get('dossier',''),action=action,label=action_labels(a['categorie_metier'])[action],operator=session['packing_operator'],at=datetime.now(timezone.utc).isoformat(),location=location)
            if action=='supplier' and a.get('ticket_id'):
                t=ns['load_ticket'](a['ticket_id']) or {}; r=t.get('reception') or {}
                # Recover the original event if the planning write succeeded but the audit write failed.
                if r.get('mode')=='scan_operateur' and r.get('packing_id')==a['esi_id'] and r.get('operation_id'):
                    if r.get('localisation')!=location:return jsonify(error='Réception déjà présente au planning avec un autre lieu. Contactez le coordinateur.'),409
                    event.update(id=r['operation_id'],at=r.get('receptionnee_le') or event['at'],operator=r.get('operator') or event['operator'])
            event['state']=packing_state(action,last.get('state'))
            event['position']=location
            event['movement_status']='En transit' if action=='load' else 'Sur place'
            warning=''
            if a['categorie_metier'] == 'PRE-PACKING' and a.get('ref_caisse'):
                parent = parent_situation(a)
                if parent and (not parent.get('resolved') or (parent.get('location') and parent['location'].casefold() != location.casefold())):
                    warning = 'Pre-packing toujours rattaché à un Packing : vérifiez la cohérence du lieu. Aucun rattachement modifié.'
            if action=='supplier':
                try: warning=sync_supplier_receipt(a,event)
                except ValueError as exc: return jsonify(error=str(exc)),409
                except Exception:
                    app.logger.exception('Synchronisation réception Packing échouée: %s',a['esi_id'])
                    return jsonify(error='Réception non confirmée. Vérifiez le planning avant de réessayer.'),503
            u=user();db('POST','utilisateurs_esi_audit','',[dict(utilisateur_id=u['id'],email=u['email'],evenement=EVENT,details=event)],prefer='return=minimal')
        confirmed = history(a['esi_id'])
        if not any(e.get('id') == event['id'] for e in confirmed):
            return jsonify(error='Opération non confirmée dans l’historique. Vérifiez avant de recommencer.'),503
        return jsonify(ok=True,event=event,warning=warning,next_action=next_packing_action(confirmed),workflow_version="R4")
    @app.get('/api/packing-projet/historique')
    def packing_project_history():
        u=getattr(g,'esi_user',None)
        if not u or u.get('profil') not in ('DEMANDEUR','GESTIONNAIRE','ADMIN'):abort(403)
        a=getpack(request.args.get('esi_id'))
        if not a:return jsonify(error='Contenant inconnu'),404
        return jsonify(history=history(a['esi_id']))

    def history_view():
        u=getattr(g,'esi_user',None)
        if not u or u.get('profil') not in ('DEMANDEUR','GESTIONNAIRE','ADMIN','OPERATEUR'): abort(403)
        if u['profil']=='OPERATEUR':
            value=str(request.args.get('esi_id') or '')
            token=str(request.args.get('k') or '')
            if request.endpoint!='packing_history_page' or not token or not hmac.compare_digest(token,ns['_article_qr_token'](value)): abort(403)
        a=getpack(request.args.get('esi_id'))
        if not a: abort(404)
        from zoneinfo import ZoneInfo
        import math
        rows=[]; offset=0
        while True:
            batch=db('GET','utilisateurs_esi_audit','select=date_evenement,details&evenement=eq.'+EVENT+'&details->>packing_id=eq.'+quote(a['esi_id'],safe='')+'&order=date_evenement.desc&limit=100&offset='+str(offset)) or []
            rows.extend(batch)
            if len(batch)<100: break
            offset+=len(batch)
        events=[]
        for row in rows:
            e=row.get('details')
            if not isinstance(e,dict): continue
            item={k:str(e.get(k) or '') for k in ('action','label','operator','location','state','movement_status')}
            item['location']=item['location'] or str(e.get('position') or '')
            stamp=e.get('at') or row.get('date_evenement') or ''
            try:
                dt=datetime.fromisoformat(str(stamp).replace('Z','+00:00'))
                if dt.tzinfo is None: dt=dt.replace(tzinfo=timezone.utc)
                dt=dt.astimezone(ZoneInfo('Europe/Paris'))
                item.update(date=dt.strftime('%d/%m/%Y'),time=dt.strftime('%H:%M:%S'))
            except (ValueError,TypeError): item.update(date='Date non renseignée',time='')
            item['label']=action_labels(a['categorie_metier']).get(item['action'],item['label'] or 'Opération')
            item['movement_status']=item['movement_status'] or ('En transit' if item['action']=='load' else 'Sur place')
            events.append(item)
        last=events[0] if events else {}
        dims=None
        def parse_dims(values):
            try:
                nums=[float(str(v).replace(',','.')) for v in values]
                return nums if all(math.isfinite(v) and v>0 for v in nums) else None
            except (TypeError,ValueError): return None
        if a['categorie_metier'] == 'PACKING' and a.get('ticket_id'):
            fiches=db('GET','fiches','select=longueur,largeur,hauteur&ticket_id=eq.'+quote(str(a['ticket_id']),safe='')+'&limit=1') or []
            if fiches: dims=parse_dims([fiches[0].get(k) for k in ('longueur','largeur','hauteur')])
        dims=dims or parse_dims([a.get(k) for k in ('longueur_cm','largeur_cm','hauteur_cm')])
        def fmt(n): return ('%.3f'%n).rstrip('0').rstrip('.').replace('.',',')
        return dict(esi=a['esi_id'],category=a['categorie_metier'],parent=parent_situation(a),reference=container_reference(a),dossier=a.get('dossier') or '',projet=a.get('projet') or '',location=last.get('location') or a.get('lieu_stockage') or 'Non renseigné',operation=last.get('label') or 'Aucun scan',state=last.get('state') or 'Non renseigné',movement=last.get('movement_status') or '',dimensions=' × '.join(fmt(v) for v in dims)+' cm' if dims else 'Non renseignées',volume=fmt(math.prod(dims)/1e6)+' m³' if dims else 'Non renseigné',events=events)

    @app.get('/packing/historique')
    def packing_history_page():
        d=history_view()
        origin=request.args.get('source')
        back='/articles?esi_id='+quote(d['esi'],safe='') if origin=='articles' or d['category']=='PRE-PACKING' else '/gestion-packing?dossier='+quote(d['dossier'],safe='')
        is_operator=g.esi_user['profil']=='OPERATEUR'
        if origin=='qr' or is_operator:
            back=url_for('article_public_page',esi_id=d['esi'],k=ns['_article_qr_token'](d['esi']),vue='identite')
        return render_template('packing_history.html',d=d,back=back,is_operator=is_operator)

    @app.get('/packing/historique/pdf')
    def packing_history_pdf():
        d=history_view()
        from io import BytesIO
        from xml.sax.saxutils import escape
        from reportlab.platypus import SimpleDocTemplate, Paragraph, LongTable, TableStyle, Spacer
        from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
        from reportlab.lib.pagesizes import A4
        from reportlab.lib import colors
        out=BytesIO(); styles=getSampleStyleSheet()
        cell=ParagraphStyle('HistoryCell',fontSize=9,leading=12,spaceAfter=0)
        head=ParagraphStyle('HistoryHead',parent=cell,textColor=colors.white)
        def para(v,style=cell): return Paragraph(escape(str(v or '—')),style)
        story=[para('ESI FINE ART — HISTORIQUE '+d['category'],styles['Title']),para(d['reference']+' · '+d['esi'],styles['Heading2']),para('Dossier '+d['dossier']+' — '+d['projet']),Spacer(1,8)]
        for k,label in [('location','Dernier lieu constaté'),('operation','Dernière opération'),('state','État'),('movement','Mouvement'),('dimensions','Dimensions extérieures' if d['category']=='PACKING' else 'Dimensions avec protection'),('volume','Volume')]:
            if d[k]: story.append(para(label+' : '+d[k]))
        parent = d.get('parent')
        if parent:
            story.append(para('Packing parent : '+parent['reference'] + (' — '+(parent.get('location') or 'Lieu non confirmé')+' · '+(parent.get('movement') or 'Mouvement non confirmé') if parent.get('resolved') else ' — Rattachement à vérifier')))
            story.append(para('Situation héritée du Packing parent ; historique ci-dessous limité aux scans directs.'))
        story.append(Spacer(1,14))
        table=LongTable([[para(h,head) for h in ('Date / heure','Opération','Opérateur','Lieu constaté')]]+[[para(e['date']+' '+e['time']),para(e['label']),para(e['operator']),para(e['location'])] for e in d['events']],colWidths=[103,155,100,165],repeatRows=1)
        table.setStyle(TableStyle([('BACKGROUND',(0,0),(-1,0),colors.HexColor('#183D59')),('VALIGN',(0,0),(-1,-1),'TOP'),('ROWBACKGROUNDS',(0,1),(-1,-1),[colors.white,colors.HexColor('#F1F5F9')]),('BOTTOMPADDING',(0,0),(-1,-1),8),('TOPPADDING',(0,0),(-1,-1),8)]))
        story.append(table if d['events'] else para('Aucune opération enregistrée.'))
        SimpleDocTemplate(out,pagesize=A4,leftMargin=36,rightMargin=36,topMargin=36,bottomMargin=36).build(story)
        out.seek(0)
        return send_file(out,mimetype='application/pdf',as_attachment=True,download_name='Historique-'+d['category']+'-'+d['esi']+'.pdf')
