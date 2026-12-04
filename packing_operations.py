"""Restricted scan workflow. Append-only operations in existing audit table, isolated from article edits."""
from datetime import datetime, timezone
from urllib.parse import quote, urlsplit, unquote
import re, uuid, hmac
from flask import request, session, g, jsonify, render_template, abort

ACTIONS = {'supplier':'Réception caisse fournisseur','load':'Chargement pour opération','pack':'Emballage réalisé','deliver':'Livraison sur site','unpack':'Déballage réalisé','empty':'Réception caisse vide'}
LOCATIONS = {'supplier','load','deliver','empty'}
EVENT = 'packing_operation_v1'

def register_packing_operations(app, ns):
    db=ns['supabase_rest_request']; public=ns['_article_row_to_public']
    def user():
        u=getattr(g,'esi_user',None)
        if not u or u.get('profil') not in ('OPERATEUR','ADMIN','GESTIONNAIRE'): abort(403)
        return u
    def csrf():
        token=session.get('esi_csrf')
        if not token or not hmac.compare_digest(token,request.headers.get('X-ESI-CSRF','')): abort(403)
    def identify_required():
        user()
        if not session.get('packing_operator'): abort(403)
    def getpack(value):
        value=str(value or '').strip()
        if len(value)>1000: return None
        if value.startswith(('https://','http://')):
            path=urlsplit(value).path
            if not path.startswith('/article/'):return None
            value=unquote(path[len('/article/'):])
        if not re.fullmatch(r'ESI-?\d+',value,re.I):return None
        rows=db('GET','articles','select=*&esi_id=eq.'+quote(value.upper(),safe='')+'&limit=1') or []
        if not rows:return None
        a=public(rows[0]); return a if a['categorie_metier']=='PACKING' else None
    def history(esi):
        rows=db('GET','utilisateurs_esi_audit','select=date_evenement,details&evenement=eq.'+EVENT+'&details->>packing_id=eq.'+quote(esi,safe='')+'&order=date_evenement.desc&limit=100') or []
        return [r['details'] for r in rows if isinstance(r.get('details'),dict)]
    @app.get('/operateur')
    def packing_operator_page():
        user(); return render_template('packing_operator.html',csrf=session.get('esi_csrf'),operator=session.get('packing_operator',''),actions=ACTIONS, can_return=user()['profil'] != 'OPERATEUR')
    @app.post('/api/operateur/identify')
    def packing_operator_identify():
        user();csrf();d=request.get_json(silent=True) or {}; first=str(d.get('prenom') or '').strip();last=str(d.get('nom') or '').strip()
        if not first or not last or len(first)>100 or len(last)>100:return jsonify(error='Nom et prénom obligatoires (100 caractères maximum).'),400
        session['packing_operator']=first+' '+last;return jsonify(ok=True,operator=session['packing_operator'])
    @app.post('/api/operateur/lookup')
    def packing_operator_lookup():
        identify_required();csrf();d=request.get_json(silent=True) or {};a=getpack(d.get('code'))
        if not a:return jsonify(error='QR code ou identifiant Packing inconnu.'),404
        raw=a.get('raw_json') or {}; ids=set(raw.get('packing_project_article_ids') or [])|set(raw.get('packing_article_esi_ids') or [])
        if a.get('ticket_id'):
            t=ns['load_ticket'](a['ticket_id']) or {};ids.update(x['esi_id'] for x in ns['_packing_article_link_summaries'](t))
        works=[]
        for chunk in ns['_chunks'](sorted(ids),50):
            for row in db('GET','articles','select=*&esi_id=in.('+ns['_in_filter'](chunk)+')') or []:
                w=public(row)
                if w['categorie_metier']=='ARTICLE' and w.get('dossier')==a.get('dossier'):works.append({k:w.get(k,'') for k in ('esi_id','reference','oeuvre_reference','oeuvre_titre','artiste')})
        return jsonify(packing={k:a.get(k,'') for k in ('esi_id','reference','dossier','projet','longueur_cm','largeur_cm','hauteur_cm')},works=works,history=history(a['esi_id'])[:10])
    @app.post('/api/operateur/action')
    def packing_operator_action():
        identify_required();csrf();d=request.get_json(silent=True) or {};a=getpack(d.get('esi_id'));action=d.get('action');location=str(d.get('location') or '').strip()
        if not a or action not in ACTIONS or len(location)>200 or (action in LOCATIONS and not location):return jsonify(error='Packing, opération ou lieu invalide.'),400
        with ns['_ARTICLE_LOCK']:
            previous=history(a['esi_id']); last=previous[0] if previous else {}
            if last.get('action')==action and last.get('location')==location:return jsonify(error='Cette opération est déjà la dernière enregistrée.'),409
            event=dict(id=str(uuid.uuid4()),packing_id=a['esi_id'],dossier=a.get('dossier',''),action=action,label=ACTIONS[action],operator=session['packing_operator'],at=datetime.now(timezone.utc).isoformat(),location=location)
            event['state']='Vide' if action in ('supplier','unpack','empty') else 'Pleine' if action=='pack' else last.get('state','Non renseigné')
            event['position']='En transit' if action=='load' else location if action in ('supplier','deliver','empty') else last.get('position') or a.get('lieu_stockage','')
            u=user();db('POST','utilisateurs_esi_audit','',[dict(utilisateur_id=u['id'],email=u['email'],evenement=EVENT,details=event)],prefer='return=minimal')
        return jsonify(ok=True,event=event)
    @app.get('/api/packing-projet/historique')
    def packing_project_history():
        u=getattr(g,'esi_user',None)
        if not u or u.get('profil') not in ('DEMANDEUR','GESTIONNAIRE','ADMIN'):abort(403)
        a=getpack(request.args.get('esi_id'))
        if not a:return jsonify(error='Packing inconnu'),404
        return jsonify(history=history(a['esi_id']))
