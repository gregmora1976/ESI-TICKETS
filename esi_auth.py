"""ESI Tickets authentication and role checks. Activated via ESI_AUTH_ENABLED=1.
Requires ESI_SESSION_SECRET (random 32+ bytes), server-only Supabase service credentials.
"""
import os, secrets, time, hmac, csv, io, re
from datetime import datetime, timezone
from functools import wraps
from urllib.parse import quote, urlsplit
from flask import request, session, jsonify, redirect, url_for, render_template_string, abort, g
from werkzeug.security import check_password_hash, generate_password_hash
from esi_operateur_home import operator_next_path, register_operator_home

ROLES = {'DEMANDEUR', 'GESTIONNAIRE', 'ADMIN', 'OPERATEUR', 'CAISSERIE', 'AGENT_PYMO', 'CLIENT_PYMO'}
AUTH_ENABLED = os.environ.get('ESI_AUTH_ENABLED', '0').strip() == '1'
_LOGIN_TRIES = {}

def is_esi_api(path):
    return path.startswith(('/api/', '/agent-pymo/api/', '/devis-caisses/api/'))

STYLE = '''<style>body{font-family:Arial,sans-serif;background:#eef5fb;color:#12324d;margin:0;display:grid;place-items:center;min-height:100vh}.card{background:white;border:1px solid #d9e7f1;border-radius:20px;padding:30px;width:min(92vw,460px);box-shadow:0 18px 55px #173c5c16}h1{margin:0 0 8px}p{color:#576c80}label{display:block;margin:14px 0 5px;font-weight:700}input,select{box-sizing:border-box;width:100%;padding:12px;border:1px solid #bfcfdd;border-radius:10px;background:#eaf6ff;color:#12324d}input:focus,select:focus{outline:2px solid #7dd3fc;outline-offset:1px}button{background:#0284c7;border:0;color:white;border-radius:10px;padding:11px 15px;font-weight:bold;cursor:pointer;margin-top:18px}.error{color:#b91c1c}.top{display:flex;align-items:center;justify-content:space-between}.top a{color:#0369a1}table{width:100%;border-collapse:collapse}td,th{border-bottom:1px solid #e2e8f0;padding:8px;text-align:left;font-size:13px}.mini{padding:5px 8px;margin:0}.wide{width:min(94vw,1100px)}.muted{font-size:12px;color:#64748b}.esi-login-brand{display:flex;align-items:center;gap:16px;margin-bottom:20px}.esi-login-brand img{width:92px;height:70px;object-fit:contain;flex-shrink:0}.esi-login-brand h1{margin:0}.esi-login-brand p{margin-top:10px}@media(max-width:380px){.esi-login-brand{gap:9px}.esi-login-brand img{width:68px;height:54px}.esi-login-brand h1{font-size:25px}}</style>'''

def register_security(app, db_request, load_ticket):
    if AUTH_ENABLED:
        secret = os.environ.get('ESI_SESSION_SECRET', '')
        if len(secret) < 32:
            raise RuntimeError('ESI_SESSION_SECRET: at least 32 random characters required when ESI_AUTH_ENABLED=1')
        app.secret_key = secret
        app.config.update(SESSION_COOKIE_HTTPONLY=True, SESSION_COOKIE_SECURE=True,
                          SESSION_COOKIE_SAMESITE='Lax', PERMANENT_SESSION_LIFETIME=__import__('datetime').timedelta(hours=10))

    if AUTH_ENABLED:
        from esi_accueil import register_accueil
        register_accueil(app, db_request)

    from esi_litiges import register_litiges
    register_litiges(app, db_request)
    from esi_qualite_terrain import register_terrain
    register_terrain(app, db_request)
    register_operator_home(app)

    def find_user(email):
        email = (email or '').strip().lower()
        if not email or len(email) > 254: return None
        rows = db_request('GET', 'utilisateurs_esi',
              'select=id,nom,prenom,email,profil,actif,mot_de_passe_hash,changement_obligatoire,updated_at'
              '&email=eq.' + quote(email, safe='') + '&limit=1') or []
        return rows[0] if rows else None

    def current_user():
        uid = session.get('esi_uid')
        if not uid: return None
        rows = db_request('GET', 'utilisateurs_esi',
             'select=id,nom,prenom,email,profil,actif,changement_obligatoire,updated_at&id=eq.' + quote(str(uid), safe='') + '&limit=1') or []
        user = rows[0] if rows else None
        if not user or not user.get('actif') or user.get('profil') not in ROLES or user.get('updated_at') != session.get('esi_session_version'):
            session.clear(); return None
        return user

    def audit(action, target='', details=''):
        try:
            user = getattr(g, 'esi_user', None)
            db_request('POST', 'utilisateurs_esi_audit', '', [{
                'utilisateur_id': user.get('id') if user else None,
                'email': (user.get('email') if user else ''), 'evenement': action, 'details': {'cible':str(target)[:250], 'message':str(details)[:1000]}
            }], prefer='return=minimal')
        except Exception:
            app.logger.exception('ESI security audit unavailable')

    def csrf():
        if not session.get('esi_csrf'): session['esi_csrf'] = secrets.token_urlsafe(32)
        return session['esi_csrf']

    def safe_next(value):
        value = str(value or '/accueil')
        parsed = urlsplit(value)
        return value if value.startswith('/') and not value.startswith('//') and '\\' not in value and not any(ord(c) < 32 for c in value) and not parsed.netloc and not parsed.scheme else '/accueil'

    def forbidden():
        if is_esi_api(request.path):
            return jsonify({'ok':False,'error':'Accès non autorisé'}), 403
        abort(403)

    @app.before_request
    def auth_before_request():
        if not AUTH_ENABLED: return None
        path = request.path
        # Collecteur qualite : seule cette route POST utilise son jeton dedie.
        if path == '/api/litiges/import' and request.method == 'POST':
            return None
        # Webhook Trello: route unique, authentifiée par signature HMAC dans le blueprint.
        if path == '/agent-pymo/trello/webhook' and request.method in ('HEAD','POST'):
            return None
        if path.startswith('/static/') or path in ('/login','/logout','/healthz','/initialiser-admin','/premiere-connexion','/demander-acces'):
            return None
        # Les QR codes existants portent une signature verifiee par la route.
        # Seuls les liens en lecture seule restent publics ; une URL sans token
        # continue a recevoir un 403 dans article_public_page / colis_public_page.
        if request.method in ('GET','HEAD') and (
            path.startswith('/article/') or path.startswith('/pre-packing/') or path.startswith('/colis/')
        ):
            return None
        try:
            user = current_user()
        except Exception:
            app.logger.exception('Authentication database unavailable')
            if is_esi_api(path):
                return jsonify({'error':'Service de connexion indisponible'}), 503
            return 'Service de connexion indisponible', 503
        g.esi_user = user
        if not user:
            if is_esi_api(path):
                return jsonify({'ok':False,'error':'Connexion requise'}),401
            return redirect('/login?next=' + quote(request.full_path if request.query_string else path, safe=''))
        if user.get('changement_obligatoire') and path not in ('/changer-mot-de-passe','/logout'):
            if is_esi_api(path):
                return jsonify({'ok':False,'error':'Changement de mot de passe obligatoire'}),403
            return redirect('/changer-mot-de-passe')
        if request.method not in ('GET','HEAD','OPTIONS'):
            # Origin check protects existing JS requests without changing every client API call.
            origin = request.headers.get('Origin')
            if origin and urlsplit(origin).netloc != request.host:
                return jsonify({'error':'Origine non autorisée'}),403
            # Browser session requests should have Origin or same-site Referer.
            referer = request.headers.get('Referer')
            if not origin and (not referer or urlsplit(referer).netloc != request.host):
                return jsonify({'error':'Requête non autorisée'}),403
        role = user['profil']
        if role == 'CLIENT_PYMO':
            # Client externe : aucune route métier interne, même en lecture.
            if path in ('/', '/accueil', '/demandeur'):
                return redirect('/client-pymo')
            if path == '/client-pymo' or path.startswith('/client-pymo/') or path == '/changer-mot-de-passe':
                return None
            return forbidden()
        if role == 'DEMANDEUR' and path in ('/', '/accueil'):
            return redirect('/demandeur')
        if path == '/' and role in ('GESTIONNAIRE', 'ADMIN'):
            return redirect('/accueil')
        if (path == '/caisserie' or path.startswith(('/caisserie/', '/api/caisserie/'))) and role not in ('ADMIN', 'CAISSERIE'):
            return forbidden()
        if role == 'CAISSERIE':
            if request.method in ('GET','HEAD','OPTIONS') and (path == '/constats/espace-client' or path.startswith('/constats/espace-client/')):
                return None
            if path in ('/', '/demandeur', '/accueil'):
                return redirect('/caisserie')
            read = request.method in ('GET', 'HEAD', 'OPTIONS')
            allowed_pages = ('/caisserie', '/changer-mot-de-passe', '/api/esi/me', '/api/status', '/api/ticket-messages/activity')
            if not (path in allowed_pages or path.startswith(('/caisserie/', '/api/caisserie/')) or path == '/api/tickets' and read or path.startswith('/api/tickets/') or read and path.startswith(('/api/articles/', '/api/referentiels/'))):
                return forbidden()
            if path.startswith('/api/tickets/'):
                parts = path[len('/api/tickets/'):].split('/')
                ticket = load_ticket(parts[0])
                if not ticket or ticket.get('module') != 'Fiche de caisse' or ticket.get('circuitCaisse') != 'DECO':
                    return forbidden()
        if role == 'GESTIONNAIRE' and path.startswith('/api/tickets/') and request.method not in ('GET','HEAD','OPTIONS'):
            parts = path[len('/api/tickets/'):].split('/')
            ticket = load_ticket(parts[0])
            if ticket and ticket.get('module') == 'Fiche de caisse' and ticket.get('circuitCaisse') == 'DECO' and not (len(parts) > 1 and parts[1] == 'messages'):
                return forbidden()
        if role == 'AGENT_PYMO':
            # Aucun accès générique aux tickets, articles, prix ou écrans de gestion.
            if path in ('/', '/demandeur', '/accueil'):
                return redirect('/agent-pymo')
            if path in ('/agent-pymo', '/changer-mot-de-passe', '/api/esi/me') or path.startswith('/agent-pymo/'):
                return None
            if (path == '/constats' or path.startswith('/constats/')) and not path.startswith('/constats/espace-client'):
                return None  # contrôle strict du client et du propriétaire dans le blueprint
            if request.method in ('GET','HEAD') and re.fullmatch(r'/api/articles/[^/]+/photo',path):
                from pymo_scope import is_pymo
                esi = path.split('/')[3]
                rows = db_request('GET','articles','select=client&esi_id=eq.'+quote(esi,safe='')+'&limit=1') or []
                if rows and is_pymo(rows[0].get('client')):
                    return None
            return forbidden()
        if path in ('/qualite-terrain', '/api/qualite-terrain', '/api/qualite-terrain/client') and role in ('ADMIN', 'OPERATEUR'):
            return None
        if role == 'OPERATEUR':
            if path in ('/', '/demandeur', '/accueil'): return redirect('/operateur/accueil')
            if not (path == '/constats' or path.startswith('/constats/')) and path not in ('/operateur/accueil', '/operateur', '/api/operateur/identify', '/api/operateur/lookup', '/api/operateur/action', '/packing/historique', '/changer-mot-de-passe', '/api/esi/me'):
                return forbidden()
        if path.startswith(('/cleaner','/api/cleaner')) and role != 'ADMIN':
            return forbidden()
        if path.startswith(('/reporting','/api/reporting','/api/export/excel','/api/restart')) and role != 'ADMIN':
            return forbidden()
        if role == 'DEMANDEUR' and (
            path.startswith(('/gestionnaire', '/cleaner', '/api/cleaner'))
        ):
            return forbidden()
        # La validation du depot et les actions physiques ne sont pas des saisies DEMANDEUR.
        if role == 'DEMANDEUR' and path.startswith('/api/reception') and request.method not in ('GET','HEAD','OPTIONS'):
            return forbidden()
        if role == 'DEMANDEUR' and path == '/api/tickets' and request.method == 'POST':
            # La creation 'Mise en caisse' lance directement l'affectation physique
            # des articles/pre-packings dans app.py : elle n'est pas une simple demande.
            if request.form.get('module','').strip() == 'Mise en caisse':
                return forbidden()
        if path.startswith('/api/reception/') and request.method not in ('GET','HEAD','OPTIONS') and role == 'DEMANDEUR':
            return forbidden()
        # Les exports PDF sont des operations en lecture seule bien qu'ils utilisent POST.
        # Tous les profils connectes peuvent assembler les fiches ; les modifications
        # des catalogues restent reservees au profil ADMIN.
        catalogue_pdf_exports = (
            '/api/catalogue-caisses/assembler',
            '/api/catalogue-methodologies/assembler',
        )
        if (path.startswith('/api/catalogue-')
                and request.method not in ('GET', 'HEAD', 'OPTIONS')
                and role != 'ADMIN'
                and not (request.method == 'POST' and path in catalogue_pdf_exports)):
            return forbidden()
        if path.startswith('/api/referentiels/') and request.method not in ('GET','HEAD','OPTIONS') and role != 'ADMIN':
            return forbidden()
        if path.startswith('/api/articles/') and request.method not in ('GET','HEAD','OPTIONS'):
            # Business change to relationships and destructive migrations are restricted.
            admin_actions = ('/bulk-delete','/delete-duplicates','/migrate','/sync-packings')
            manager_actions = ('/bulk-update','/colis','/dissocier','/link-search','/import-prepacking','/import-excel')
            if any(x in path for x in admin_actions) and role != 'ADMIN': return forbidden()
            if any(x in path for x in manager_actions) and role == 'DEMANDEUR': return forbidden()
            if request.method == 'DELETE' and role == 'DEMANDEUR': return forbidden()
        if path.startswith('/api/tickets'):
            is_write = request.method not in ('GET','HEAD','OPTIONS')
            if is_write:
                suffix = path[len('/api/tickets'):]
                # All operational validation, status, reception, file linking managed by gestionnaires.
                operational = ('/status','/localisation','/reception-','/enlevement','/bon-livraison',
                               '/manager-sheet','/fiche','/articles-lies','/valider-sortie','/annuler-enlevement',
                               '/validate-aller-voir','/modifier-sortie')
                if any(x in suffix for x in operational) and role == 'DEMANDEUR':
                    return forbidden()  # Le DEMANDEUR ne peut JAMAIS changer un statut, y compris le sien.
                if request.method == 'DELETE' and role != 'ADMIN': return forbidden()
                if request.method == 'PUT' and role == 'DEMANDEUR':
                    parts = suffix.strip('/').split('/')
                    if len(parts) != 1: return forbidden()
                    ticket = load_ticket(parts[0])
                    # Old tickets are not silently attributed to someone.
                    if not ticket or str(ticket.get('created_by_email') or '').lower() != str(user['email']).lower():
                        return forbidden()
                    # Bloquer les actions opérationnelles même via PUT générique.
                    change = request.get_json(silent=True) or {}
                    if not isinstance(change, dict): return forbidden()
                    allowed = {
                        'dossier','ref','preteur','expo','objet','chargeProjet',
                        'typeCaisse','dimensions','dateEmballage','prixDevis',
                        'dateRdv','heureRdv','typeVisite','lieuRdv',
                        'contactRdv','commentaire'
                    }
                    if not set(change).issubset(allowed):
                        return forbidden()
                if role == 'DEMANDEUR' and suffix and suffix.strip('/') and '/' in suffix.strip('/'):
                    # Seuls les messages sont autorises en POST ; la liste blanche
                    # empeche d'atteindre de nouvelles routes a effet de bord.
                    if not (request.method == 'POST' and suffix.endswith('/messages')):
                        return forbidden()
        if path.startswith('/api/aller-voir/') and request.method not in ('GET','HEAD','OPTIONS') and role == 'DEMANDEUR':
            return forbidden()
        return None

    @app.route('/login', methods=['GET', 'POST'], endpoint='esi_secure_login')
    def auth_login():
        # Connexion en deux etapes : e-mail, puis mot de passe ou activation.
        if not AUTH_ENABLED:
            return redirect('/demandeur')

        error = ''
        stage = 'email'
        email = ''
        show_bootstrap = False
        next_path = safe_next(request.args.get('next') or session.get('esi_login_next'))
        if not session.get('esi_login_csrf'):
            session['esi_login_csrf'] = secrets.token_urlsafe(32)
        flow_csrf = session['esi_login_csrf']

        if request.method == 'POST':
            if not hmac.compare_digest(request.form.get('csrf', ''), flow_csrf):
                abort(403)
            next_path = safe_next(request.form.get('next') or session.get('esi_login_next'))
            step = request.form.get('step', 'email')
            email = (request.form.get('email') or '').strip().lower()
            ip = request.remote_addr or '-'
            now = time.monotonic()
            # La limitation s'applique aussi aux essais de code d'activation.
            bucket = 'login-flow:' + ip + ':' + email[:254]
            tries = [t for t in _LOGIN_TRIES.get(bucket, []) if now - t < 900]
            max_tries = 20 if step == 'email' else 8
            if len(tries) >= max_tries:
                error = 'Trop de tentatives. Réessaie plus tard.'
                stage = 'email'
            else:
                tries.append(now)
                _LOGIN_TRIES[bucket] = tries
                if step == 'email':
                    if not re.fullmatch(r'[^\s@]+@[^\s@]+\.[^\s@]+', email) or len(email) > 254:
                        error = 'Saisis une adresse e-mail valide.'
                    else:
                        session['esi_login_email'] = email
                        session['esi_login_next'] = next_path
                        try:
                            user = find_user(email)
                        except Exception:
                            app.logger.exception('ESI login: user lookup failed')
                            return 'Service de connexion indisponible', 503
                        if not user or not user.get('actif'):
                            stage = 'unknown'
                        elif user.get('mot_de_passe_hash'):
                            stage = 'password'
                        else:
                            stage = 'activate'
                elif step in ('password', 'activate'):
                    # On ne peut pas choisir un autre compte en modifiant le formulaire.
                    if email != session.get('esi_login_email'):
                        abort(403)
                    try:
                        user = find_user(email)
                    except Exception:
                        app.logger.exception('ESI login: user lookup failed')
                        return 'Service de connexion indisponible', 503
                    if not user or not user.get('actif'):
                        stage = 'unknown'
                    elif step == 'password':
                        stage = 'password'
                        password = request.form.get('password', '')
                        if (user.get('mot_de_passe_hash') and
                                check_password_hash(user['mot_de_passe_hash'], password)):
                            session.clear()
                            session.permanent = True
                            session['esi_uid'] = str(user['id'])
                            session['esi_csrf'] = secrets.token_urlsafe(32)
                            session['esi_session_version'] = user.get('updated_at')
                            g.esi_user = user
                            _LOGIN_TRIES.pop(bucket, None)
                            try:
                                db_request('PATCH', 'utilisateurs_esi',
                                           'id=eq.' + quote(str(user['id']), safe=''),
                                           {'dernier_acces_at': datetime.now(timezone.utc).isoformat()},
                                           prefer='return=minimal')
                            except Exception:
                                app.logger.exception('Unable to update last access')
                            audit('login', email)
                            if user.get('changement_obligatoire'):
                                return redirect('/changer-mot-de-passe?next=' + quote(next_path, safe=''))
                            if user['profil']=='CLIENT_PYMO':
                                return redirect('/client-pymo')
                            if user['profil']=='AGENT_PYMO':
                                return redirect('/agent-pymo')
                            if user['profil']=='DEMANDEUR' and urlsplit(next_path).path in ('/', '/accueil'):
                                return redirect('/demandeur')
                            return redirect(operator_next_path(next_path) if user['profil']=='OPERATEUR' else next_path)
                        error = 'Mot de passe incorrect.'
                    else:
                        stage = 'activate'
                        if user.get('mot_de_passe_hash'):
                            stage = 'password'
                            error = 'Compte deja active : utilise ton mot de passe.'
                        else:
                            new_password = request.form.get('password', '')
                            confirmation = request.form.get('confirm', '')
                            bootstrap_token = os.environ.get('ESI_BOOTSTRAP_TOKEN', '')
                            bootstrap_target = os.environ.get('ESI_BOOTSTRAP_ADMIN_EMAIL', '').strip().lower()
                            needs_bootstrap = user.get('profil') == 'ADMIN' and bool(bootstrap_token)
                            bootstrap_ok = (len(bootstrap_token) >= 32 and email == bootstrap_target and
                                            hmac.compare_digest(request.form.get('code_admin', ''), bootstrap_token))
                            if len(new_password) < 10 or len(new_password) > 128 or new_password != confirmation:
                                error = 'Choisis deux mots de passe identiques de 10 a 128 caracteres.'
                            elif needs_bootstrap and not bootstrap_ok:
                                error = 'Initialisation ADMIN non autorisee : verifie le code et le compte configure dans Render.'
                            else:
                                try:
                                    result = db_request(
                                        'PATCH', 'utilisateurs_esi',
                                        'id=eq.' + quote(str(user['id']), safe='') + '&mot_de_passe_hash=is.null',
                                        {'mot_de_passe_hash': generate_password_hash(new_password, method='scrypt'),
                                         'changement_obligatoire': False,
                                         'updated_at': datetime.now(timezone.utc).isoformat()},
                                        prefer='return=representation') or []
                                except Exception:
                                    app.logger.exception('ESI login: account activation failed')
                                    error = 'Activation indisponible. Réessaie ou contacte un administrateur.'
                                else:
                                    if result:
                                        audit('account_activated', email)
                                        stage = 'activated'
                                        session.pop('esi_login_email', None)
                                        session['esi_login_next'] = next_path
                                        _LOGIN_TRIES.pop(bucket, None)
                                    else:
                                        stage = 'password'
                                        error = 'Ce compte a deja ete active. Connecte-toi.'
                else:
                    abort(400)

        if stage == 'activate':
            token = os.environ.get('ESI_BOOTSTRAP_TOKEN', '')
            target = os.environ.get('ESI_BOOTSTRAP_ADMIN_EMAIL', '').strip().lower()
            show_bootstrap = bool(token and email == target)

        page = '''<!doctype html><html lang="fr"><meta charset="utf-8">
        <meta name="viewport" content="width=device-width,initial-scale=1">
        <title>Connexion ESI TICKETS</title>''' + STYLE + '''
        <div class="card"><div class="esi-login-brand"><img src="/static/logo.png" alt="Logo ESI"><div><h1>ESI TICKETS</h1><p>Connexion professionnelle</p></div></div>
        {% if stage == 'email' %}
          <form method="post" action="/login">
            <input type="hidden" name="csrf" value="{{csrf}}">
            <input type="hidden" name="step" value="email">
            <input type="hidden" name="next" value="{{next_path}}">
            <label>Renseignez votre adresse e-mail</label>
            <input name="email" type="email" value="{{email}}" autocomplete="username" maxlength="254" required autofocus>
            <label style="display:flex;align-items:center;gap:8px;font-size:14px;font-weight:normal"><input id="remember-email" type="checkbox" checked style="width:auto;margin:0"> Mémoriser mon adresse sur cet appareil</label>
            <button type="submit">CONTINUER</button>
            <script>
            (()=>{const box=document.getElementById('remember-email'),form=box.form,email=form.elements.email,key='esi.login.email.v1';
              try{const saved=localStorage.getItem(key);box.checked=localStorage.getItem(key+'.disabled')!=='1';if(box.checked&&!email.value&&saved)email.value=saved;}catch(e){}
              function forget(){try{localStorage.removeItem(key);localStorage.setItem(key+'.disabled','1')}catch(e){}}
              box.addEventListener('change',()=>{if(!box.checked)forget()});
              form.addEventListener('submit',()=>{if(!box.checked){forget();return}try{localStorage.setItem(key,email.value.trim().toLowerCase());localStorage.removeItem(key+'.disabled')}catch(e){}});
            })();
            </script>
          </form>
          <p><a href="/demander-acces">Demander un compte ou une réinitialisation</a></p>
        {% elif stage == 'unknown' %}
          <p>Ce compte n'est pas disponible pour la connexion.</p>
          <p><a href="/demander-acces">Demander un accès</a></p>
          <p><a href="/login">Utiliser une autre adresse</a></p>
        {% elif stage == 'password' %}
          <p>Bienvenue · {{email}}</p>
          <form method="post" action="/login">
            <input type="hidden" name="csrf" value="{{csrf}}">
            <input type="hidden" name="step" value="password">
            <input type="hidden" name="next" value="{{next_path}}">
            <input type="hidden" name="email" value="{{email}}">
            <label>Mot de passe</label>
            <input name="password" type="password" autocomplete="current-password" required autofocus>
            <button type="submit">SE CONNECTER</button>
          </form>
          <p><a href="/demander-acces">Mot de passe oublié ?</a></p>
          <p><a href="/login">Changer d'adresse e-mail</a></p>
        {% elif stage == 'activate' %}
          <p>Première connexion · {{email}}</p>
          <p>Crée ton mot de passe personnel (10 caractères minimum).</p>
          <form method="post" action="/login">
            <input type="hidden" name="csrf" value="{{csrf}}">
            <input type="hidden" name="step" value="activate">
            <input type="hidden" name="next" value="{{next_path}}">
            <input type="hidden" name="email" value="{{email}}">
            <label>Choisir mon mot de passe</label>
            <input name="password" type="password" minlength="10" maxlength="128" autocomplete="new-password" required autofocus>
            <label>Confirmer le mot de passe</label>
            <input name="confirm" type="password" minlength="10" maxlength="128" autocomplete="new-password" required>
            {% if show_bootstrap %}
              <label>Code de mise en service ADMIN</label>
              <input name="code_admin" type="password" autocomplete="off" required>
            {% endif %}
            <button type="submit">ACTIVER MON COMPTE</button>
          </form>
          <p><a href="/login">Changer d'adresse e-mail</a></p>
        {% elif stage == 'activated' %}
          <p>Ton compte est activé.</p>
          <p><a href="{{ url_for('esi_secure_login', next=next_path) }}">Se connecter</a></p>
        {% endif %}
        {% if error %}<p class="error">{{error}}</p>{% endif %}
        </div></html>'''
        response = render_template_string(page, stage=stage, email=email, error=error,
                                          csrf=flow_csrf, next_path=next_path,
                                          show_bootstrap=show_bootstrap)
        return response

    @app.route('/initialiser-admin', methods=['GET','POST'])
    def auth_bootstrap_admin():
        if not AUTH_ENABLED: abort(404)
        target = os.environ.get('ESI_BOOTSTRAP_ADMIN_EMAIL','').strip().lower()
        token = os.environ.get('ESI_BOOTSTRAP_TOKEN','')
        if not target or len(token) < 32: abort(404)
        user = find_user(target)
        if not user or user.get('profil') != 'ADMIN' or not user.get('actif') or user.get('mot_de_passe_hash'):
            abort(404)
        error=''; done=False; generated=''
        if request.method == 'POST':
            key='bootstrap:'+str(request.remote_addr)
            now=time.monotonic(); tries=[x for x in _LOGIN_TRIES.get(key,[]) if now-x<3600]
            if len(tries)>=5: abort(429)
            tries.append(now); _LOGIN_TRIES[key]=tries
            if not hmac.compare_digest(request.form.get('code',''),token):
                error='Code de mise en service incorrect.'
            else:
                generated=secrets.token_urlsafe(22)
                db_request('PATCH','utilisateurs_esi','id=eq.'+quote(str(user['id']),safe=''),
                    {'mot_de_passe_hash':generate_password_hash(generated,method='scrypt'),
                     'changement_obligatoire':True,'updated_at':datetime.now(timezone.utc).isoformat()},
                    prefer='return=minimal')
                done=True
        body='''<div class="card"><h1>Initialisation administrateur ESI</h1>{% if done %}<p>Mot de passe provisoire à conserver confidentiellement ; affiché une seule fois.</p><pre style="white-space:pre-wrap;overflow-wrap:anywhere">{{generated}}</pre><p>Supprimer immédiatement ESI_BOOTSTRAP_TOKEN et ESI_BOOTSTRAP_ADMIN_EMAIL des variables Render, puis <a href="/login">se connecter</a>.</p>{% else %}<p>Opération unique réservée au responsable du déploiement.</p><form method="post"><label>Code de mise en service</label><input type="password" name="code" required><button>Initialiser le premier administrateur</button></form>{% if error %}<p class="error">{{error}}</p>{% endif %}{% endif %}</div>'''
        return render_template_string('<!doctype html><html lang="fr"><meta charset="utf-8">'+STYLE+body+'</html>',done=done,generated=generated,error=error)

    @app.route('/logout',methods=['POST'])
    def auth_logout():
        if not AUTH_ENABLED: return redirect('/demandeur')
        token = session.get('esi_csrf')
        if not token or not hmac.compare_digest(request.form.get('csrf',''), token): abort(403)
        next_path = safe_next(request.form.get('next'))
        session.clear()
        if next_path.startswith('/article/'):
            return redirect('/login?next=' + quote(next_path, safe=''))
        return redirect('/login')

    @app.route('/changer-mot-de-passe',methods=['GET','POST'])
    def auth_change_password():
        if not AUTH_ENABLED: return redirect('/demandeur')
        user = current_user()
        if not user: return redirect('/login')
        error = ''; success=False
        next_path = safe_next(request.args.get('next'))
        if user['profil'] == 'DEMANDEUR' and urlsplit(next_path).path in ('/', '/accueil'):
            next_path = '/demandeur'
        if user['profil'] == 'OPERATEUR':
            next_path = operator_next_path(next_path)
        if request.method == 'POST':
            if not hmac.compare_digest(request.form.get('csrf',''), session.get('esi_csrf','')): abort(403)
            old = request.form.get('ancien',''); new = request.form.get('nouveau','')
            rows = db_request('GET','utilisateurs_esi','select=mot_de_passe_hash&id=eq.'+quote(str(user['id']),safe='')+'&limit=1') or []
            valid = rows and rows[0].get('mot_de_passe_hash') and check_password_hash(rows[0]['mot_de_passe_hash'],old)
            if not valid: error='Mot de passe actuel incorrect.'
            elif len(new) < 10 or len(new) > 128 or new == old: error='Choisis un nouveau mot de passe différent, de 10 caractères minimum.'
            else:
                new_version = datetime.now(timezone.utc).isoformat()
                db_request('PATCH','utilisateurs_esi','id=eq.'+quote(str(user['id']),safe=''),
                           {'mot_de_passe_hash':generate_password_hash(new,method='scrypt'), 'changement_obligatoire':False,
                            'updated_at':new_version},prefer='return=minimal')
                refreshed = db_request('GET','utilisateurs_esi','select=updated_at&id=eq.'+quote(str(user['id']),safe='')+'&limit=1')
                session['esi_session_version'] = refreshed[0]['updated_at']
                audit('password_changed',user['email']);success=True
        return render_template_string('''<!doctype html><html lang="fr"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Mot de passe ESI</title>'''+STYLE+'''<div class="card"><h1>Changer mon mot de passe</h1><p>Choisir au moins 10 caractères.</p>{% if success %}<p>Mot de passe modifié. <a href="{{next_path}}">Accéder à ESI TICKETS</a></p>{% else %}<form method="post"><input type="hidden" name="csrf" value="{{csrf}}"><label>Mot de passe actuel</label><input name="ancien" type="password" autocomplete="current-password" required><label>Nouveau mot de passe</label><input name="nouveau" type="password" autocomplete="new-password" minlength="10" required><button>ENREGISTRER</button>{% if error %}<p class="error">{{error}}</p>{% endif %}</form>{% endif %}</div></html>''',csrf=csrf(),error=error,success=success,next_path=next_path)

    @app.route('/api/esi/me',methods=['GET'])
    def auth_me():
        if not AUTH_ENABLED: return jsonify({'enabled':False})
        u=current_user()
        return jsonify({'enabled':True,'email':u['email'],'profil':u['profil'],'nom':u['nom'],'prenom':u['prenom'],'csrf':csrf()})

    @app.route('/admin/utilisateurs',methods=['GET'])
    def auth_admin_users():
        if not AUTH_ENABLED: abort(404)
        user = current_user()
        if not user or user['profil']!='ADMIN':abort(403)
        rows=db_request('GET','utilisateurs_esi','select=id,nom,prenom,email,profil,actif,changement_obligatoire,dernier_acces_at&email=not.like.*@archive-esi.invalid&order=nom.asc&limit=2000') or []
        page = '''<!doctype html><html lang="fr"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Administration utilisateurs ESI</title>''' + STYLE + '''
        <style>
          .user-table-wrap{overflow-x:auto;margin-top:16px}
          .user-table{min-width:1060px}
          .user-table th,.user-table td{vertical-align:middle;padding:10px 7px}
          .user-table input,.user-table select{min-width:0;width:100%;padding:9px;border-radius:9px}
          .user-table .user-action{min-width:0;white-space:nowrap}
          .user-table button{margin:3px 0}
          .user-table .user-action form{margin:4px 0}
          .user-table .user-action .mini{font-size:12px;padding:9px 10px}
          .user-table .user-name{width:17%}.user-table .user-first{width:13%}
          .user-table .user-email{width:25%}.user-table .user-role{width:14%}
          .user-table .user-active{width:11%}.user-table .user-action{width:20%}
          .user-edit-form{display:contents}
          .user-table tr:has(input:focus){background:#f0f9ff}
        </style>
        <div class="card wide">
          <div class="top"><h1>ADMIN · UTILISATEURS</h1><a href="/administrateur">Retour administration</a></div>
          <p>{{users|length}} collaborateurs · Modifie les champs sur une ligne, puis clique sur ENREGISTRER. Les mots de passe ne sont jamais affichés.</p>
          <h3>Ajouter un utilisateur</h3>
          <form method="post" action="/admin/utilisateurs/ajouter">
            <input type="hidden" name="csrf" value="{{csrf}}">
            <label>Nom</label><input name="nom" maxlength="100" placeholder="Nom" required>
            <label>Prénom</label><input name="prenom" maxlength="100" placeholder="Prénom">
            <label>Adresse e-mail</label><input name="email" type="email" maxlength="254" placeholder="Adresse professionnelle" required>
            <label>Profil</label><select name="profil"><option>DEMANDEUR</option><option>GESTIONNAIRE</option><option>CAISSERIE</option><option>ADMIN</option><option>OPERATEUR</option><option value="AGENT_PYMO">AGENT PYMO</option><option value="CLIENT_PYMO">CLIENT PYMO</option></select>
            <button>AJOUTER UN UTILISATEUR</button>
          </form>
          <p><a href="/admin/journal">Consulter le journal d'activité</a></p>
          <h3>Importer de nouveaux comptes</h3>
          <form method="post" action="/admin/utilisateurs/importer" enctype="multipart/form-data">
            <input type="hidden" name="csrf" value="{{csrf}}">
            <input name="fichier" type="file" accept=".csv,text/csv" required>
            <button>IMPORTER LE CSV</button>
          </form>
          <h3>Comptes existants</h3>
          <div class="user-table-wrap"><table class="user-table">
            <tr><th class="user-name">Nom</th><th class="user-first">Prénom</th><th class="user-email">E-mail</th>
              <th class="user-role">Profil</th><th class="user-active">État</th><th class="user-action">Actions</th></tr>
            {% for u in users %}
            <tr>
              <td><input form="edit-user-{{loop.index}}" aria-label="Nom" name="nom" maxlength="100" value="{{u.nom or ''}}" required></td>
              <td><input form="edit-user-{{loop.index}}" aria-label="Prénom" name="prenom" maxlength="100" value="{{u.prenom or ''}}"></td>
              <td><input form="edit-user-{{loop.index}}" aria-label="Adresse e-mail" name="email" type="email" maxlength="254" value="{{u.email}}" required></td>
              <td><select form="edit-user-{{loop.index}}" aria-label="Profil" name="profil">
                <option value="DEMANDEUR" {% if u.profil=='DEMANDEUR' %}selected{% endif %}>DEMANDEUR</option>
                <option value="GESTIONNAIRE" {% if u.profil=='GESTIONNAIRE' %}selected{% endif %}>GESTIONNAIRE</option><option value="CAISSERIE" {% if u.profil=='CAISSERIE' %}selected{% endif %}>CAISSERIE</option>
                <option value="ADMIN" {% if u.profil=='ADMIN' %}selected{% endif %}>ADMIN</option><option value="OPERATEUR" {% if u.profil=='OPERATEUR' %}selected{% endif %}>OPERATEUR</option><option value="AGENT_PYMO" {% if u.profil=='AGENT_PYMO' %}selected{% endif %}>AGENT PYMO</option><option value="CLIENT_PYMO" {% if u.profil=='CLIENT_PYMO' %}selected{% endif %}>CLIENT PYMO</option>
              </select></td>
              <td><select form="edit-user-{{loop.index}}" aria-label="Compte actif" name="actif">
                <option value="true" {% if u.actif %}selected{% endif %}>Actif</option>
                <option value="false" {% if not u.actif %}selected{% endif %}>Inactif</option>
              </select></td>
              <td class="user-action">
                <form id="edit-user-{{loop.index}}" method="post" action="/admin/utilisateurs/modifier"
                  onsubmit="return confirm('Enregistrer les modifications de ce compte ?');">
                  <input type="hidden" name="csrf" value="{{csrf}}">
                  <input type="hidden" name="id" value="{{u.id}}">
                  <button class="mini" type="submit">ENREGISTRER</button>
                </form>
                <form method="post" action="/admin/utilisateurs/reinitialiser"
                  onsubmit="return confirm('Réinitialiser le mot de passe de ce compte ?');">
                  <input type="hidden" name="csrf" value="{{csrf}}">
                  <input type="hidden" name="id" value="{{u.id}}">
                  <button class="mini" type="submit" style="background:#b45309">Réinitialiser l’accès</button>
                </form>
                {% if u.id|string != admin_id %}<form method="post" action="/admin/utilisateurs/supprimer" style="display:inline-block;margin:4px" onsubmit="return confirm('Supprimer cet accès ? Le compte sera archivé, son historique conservé et son adresse e-mail libérée.');"><input type="hidden" name="csrf" value="{{csrf}}"><input type="hidden" name="id" value="{{u.id}}"><button type="submit" class="mini" style="background:#fee2e2;color:#991b1b;border:1px solid #fecaca;padding:6px 9px;margin:0;font-size:12px">SUPPRIMER</button></form>{% endif %}
              </td>
            </tr>
            {% endfor %}
          </table></div>
          <p class="muted">Changer l'e-mail, le profil ou l'état d'un compte déconnecte ses sessions en cours. Un administrateur ne peut pas désactiver son propre compte.</p>
        </div></html>'''
        return render_template_string(page, users=rows, csrf=csrf(), admin_id=str(user['id']))

    def check_admin_post():
        user=current_user()
        if not user or user['profil']!='ADMIN':abort(403)
        if not hmac.compare_digest(request.form.get('csrf',''),session.get('esi_csrf','')):abort(403)
        return user

    @app.route('/admin/journal')
    def auth_admin_audit_page():
        if not AUTH_ENABLED:abort(404)
        user=current_user()
        if not user or user['profil']!='ADMIN':abort(403)
        rows=db_request('GET','utilisateurs_esi_audit',
            'select=date_evenement,email,evenement,details&order=date_evenement.desc&limit=200') or []
        page='''<!doctype html><html lang="fr"><meta charset="utf-8"><title>Journal ESI</title>'''+STYLE+'''<div class="card wide"><h1>Journal des accès et modifications</h1><p><a href="/admin/utilisateurs">Retour aux utilisateurs</a></p><table><tr><th>Date</th><th>Utilisateur</th><th>Action</th><th>Détails</th></tr>{% for r in rows %}<tr><td>{{r.date_evenement}}</td><td>{{r.email}}</td><td>{{r.evenement}}</td><td>{{r.details}}</td></tr>{% endfor %}</table></div></html>'''
        return render_template_string(page,rows=rows)

    @app.route('/admin/utilisateurs/ajouter',methods=['POST'])
    def auth_admin_add():
        admin=check_admin_post()
        email=request.form.get('email','').strip().lower(); role=request.form.get('profil','DEMANDEUR')
        if not re.fullmatch(r'[^\s@]+@[^\s@]+\.[^\s@]+',email) or role not in ROLES:abort(400)
        if find_user(email): abort(409)
        db_request('POST','utilisateurs_esi','',[{'nom':request.form.get('nom','').strip(),
                  'prenom':request.form.get('prenom','').strip(),'email':email,'profil':role,'actif':True,
                  'changement_obligatoire':False}],prefer='return=minimal')
        audit('user_created',email)
        return redirect('/admin/utilisateurs')

    @app.route('/admin/utilisateurs/modifier',methods=['POST'])
    def auth_admin_edit():
        admin = check_admin_post()
        uid = request.form.get('id','').strip()
        nom = request.form.get('nom','').strip()
        prenom = request.form.get('prenom','').strip()
        email = request.form.get('email','').strip().lower()
        role = request.form.get('profil','').strip()
        active_value = request.form.get('actif','')
        if not uid or not nom or len(nom) > 100 or len(prenom) > 100:
            abort(400, 'Nom invalide (100 caractères maximum).')
        if not re.fullmatch(r'[^\s@]{1,64}@[^\s@]{1,190}\.[^\s@]{2,}', email) or len(email) > 254:
            abort(400, 'Adresse e-mail invalide.')
        if role not in ROLES or active_value not in ('true','false'):
            abort(400, 'Profil ou état invalide.')
        active = active_value == 'true'
        existing = db_request('GET', 'utilisateurs_esi',
            'select=id,nom,prenom,email,profil,actif&id=eq.' + quote(uid, safe='') + '&limit=1') or []
        if not existing:
            abort(404, 'Utilisateur introuvable.')
        previous = existing[0]
        if str(previous.get('email','')).endswith('@archive-esi.invalid') or email.endswith('@archive-esi.invalid'):
            abort(400, 'Compte ou adresse réservée aux archives.')
        if uid == str(admin['id']) and (not active or role != 'ADMIN'):
            abort(400, 'Impossible de désactiver son propre accès administrateur.')
        found = find_user(email)
        if found and str(found['id']) != uid:
            abort(409, 'Cette adresse e-mail est déjà utilisée par un autre compte.')
        updates = {'nom':nom, 'prenom':prenom, 'email':email, 'profil':role, 'actif':active}
        changed = {key:value for key,value in updates.items() if previous.get(key) != value}
        if not changed:
            return redirect('/admin/utilisateurs')
        changed['updated_at'] = datetime.now(timezone.utc).isoformat()
        db_request('PATCH','utilisateurs_esi','id=eq.' + quote(uid, safe=''),
                   changed,prefer='return=minimal')
        audit('user_updated', previous.get('email',''),
              'champs=' + ','.join(key for key in changed if key != 'updated_at') +
              '; nouvelle_adresse=' + email)
        if uid == str(admin['id']):
            # Tout changement du compte courant invalide la version de session.
            session.clear()
            return redirect('/login')
        return redirect('/admin/utilisateurs')

    @app.route('/admin/utilisateurs/supprimer', methods=['POST'])
    def auth_admin_delete():
        if not AUTH_ENABLED: abort(404)
        admin = check_admin_post()
        uid = request.form.get('id', '').strip()
        if not uid or uid == str(admin['id']):
            abort(400, 'Impossible de supprimer son propre compte.')
        query = 'id=eq.' + quote(uid, safe='')
        rows = db_request('GET', 'utilisateurs_esi', 'select=id,email,profil,actif,updated_at&' + query + '&limit=1') or []
        if not rows: abort(404, 'Utilisateur introuvable.')
        target = rows[0]
        if str(target['email']).endswith('@archive-esi.invalid'):
            abort(409, 'Compte déjà archivé.')
        if target['profil'] == 'ADMIN' and target['actif']:
            others = db_request('GET', 'utilisateurs_esi', 'select=id&profil=eq.ADMIN&actif=eq.true&id=neq.' + quote(uid, safe='') + '&limit=1') or []
            if not others: abort(400, 'Impossible de supprimer le dernier administrateur actif.')
        # Preserve the row and its foreign keys. The old login is freed and sessions are revoked.
        archive_email = 'archive-' + secrets.token_hex(16) + '@archive-esi.invalid'
        changed = db_request('PATCH', 'utilisateurs_esi', query + '&email=eq.' + quote(target['email'], safe=''), {
            'email':archive_email, 'actif':False, 'mot_de_passe_hash':None,
            'changement_obligatoire':False, 'updated_at':datetime.now(timezone.utc).isoformat()
        }, prefer='return=representation')
        if not changed: abort(409, 'Le compte a changé ; actualisez la page.')
        audit('user_archived', target['email'], 'id=' + uid)
        return redirect('/administrateur')

    @app.route('/admin/utilisateurs/reinitialiser', methods=['POST'])
    def auth_admin_reset_password():
        check_admin_post()
        uid = request.form.get('id','')
        rows = db_request('GET','utilisateurs_esi',
            'select=id,email,actif&id=eq.'+quote(uid,safe='')+'&limit=1') or []
        if not rows: abort(404)
        db_request('PATCH','utilisateurs_esi','id=eq.'+quote(uid,safe=''),
            {'mot_de_passe_hash':None,'changement_obligatoire':False,
             'updated_at':datetime.now(timezone.utc).isoformat()},prefer='return=minimal')
        audit('password_reset_by_admin',rows[0]['email'])
        return redirect('/administrateur')

    @app.route('/admin/utilisateurs/importer',methods=['POST'])
    def auth_admin_import():
        check_admin_post()
        file=request.files.get('fichier')
        if not file: abort(400)
        raw=file.read(2_000_001)
        if len(raw)>2_000_000: abort(413)
        try: content=raw.decode('utf-8-sig')
        except UnicodeDecodeError: abort(400,'CSV doit être en UTF-8')
        reader=csv.DictReader(io.StringIO(content),delimiter=';')
        if not {'nom','prenom','email','profil','actif'}.issubset(set(reader.fieldnames or [])):
            abort(400,'Colonnes attendues: nom;prenom;email;profil;actif')
        new=[];skipped=0;seen=set()
        for row in reader:
            email=str(row.get('email') or '').strip().lower()
            role=str(row.get('profil') or 'DEMANDEUR').strip().upper()
            active=str(row.get('actif') or 'true').strip().lower() in ('1','true','oui','yes')
            if not re.fullmatch(r'[^\s@]+@[^\s@]+\.[^\s@]+',email) or role not in ROLES:
                abort(400,'Adresse ou profil invalide dans le CSV')
            if not active or email in seen or find_user(email):
                skipped+=1;continue
            seen.add(email)
            new.append({'nom':str(row.get('nom') or '').strip(),'prenom':str(row.get('prenom') or '').strip(),
                'email':email,'profil':role,'actif':True,'changement_obligatoire':False})
        if new:
            db_request('POST','utilisateurs_esi','',new,prefer='return=minimal')
            audit('users_imported',str(len(new)))
        body='<div class="card"><h1>Import terminé</h1><p>{{count}} ajouté(s), {{skipped}} ignoré(s).</p><p>Les utilisateurs pourront créer leur mot de passe à la première connexion.</p><a href="/admin/utilisateurs">Retour</a></div>'
        return render_template_string('<!doctype html><html lang="fr"><meta charset="utf-8">'+STYLE+body+'</html>',count=len(new),skipped=skipped)

    # ---- Activation autonome et demandes d'accès : SANS vérification par e-mail (choix ESI). ----
    # Une adresse autorisée non activée peut être revendiquée par son premier demandeur.
    # Ce risque est assumé et doit être traité avant la mise en production.
    def public_csrf():
        if not session.get('esi_public_csrf'): session['esi_public_csrf'] = secrets.token_urlsafe(32)
        return session['esi_public_csrf']

    def public_post_allowed(bucket):
        if not hmac.compare_digest(request.form.get('csrf',''), session.get('esi_public_csrf','')): abort(403)
        now=time.monotonic()
        key=bucket+':'+(request.remote_addr or '-')
        trials=[x for x in _LOGIN_TRIES.get(key,[]) if now-x < 3600]
        if len(trials)>=8: abort(429)
        trials.append(now); _LOGIN_TRIES[key]=trials

    def valid_email(email):
        return len(email) <= 254 and bool(re.fullmatch(r'[^\s@]{1,64}@[^\s@]{1,190}\.[^\s@]{2,}',email))

    @app.route('/premiere-connexion',methods=['GET','POST'])
    def esi_first_login():
        if not AUTH_ENABLED:return redirect('/demandeur')
        error='';done=False
        if request.method=='POST':
            public_post_allowed('activate')
            email=request.form.get('email','').strip().lower()
            passwd=request.form.get('password','')
            confirm=request.form.get('confirm','')
            if not valid_email(email) or len(passwd)<10 or len(passwd)>128 or passwd!=confirm:
                error='Vérifie ton adresse et choisis deux mots de passe identiques (10 à 128 caractères).'
            else:
                user=find_user(email)
                # Un premier ADMIN ne peut pas s'attribuer un compte par simple
                # connaissance de son e-mail pendant la mise en service.
                # Le jeton de mise en service permet d'activer uniquement le compte
                # ADMIN explicitement désigné dans Render, sans autre fichier.
                bootstrap_token = os.environ.get('ESI_BOOTSTRAP_TOKEN', '')
                bootstrap_target = os.environ.get('ESI_BOOTSTRAP_ADMIN_EMAIL', '').strip().lower()
                needs_bootstrap = bool(user and user.get('profil') == 'ADMIN' and bootstrap_token)
                bootstrap_ok = (
                    len(bootstrap_token) >= 32
                    and email == bootstrap_target
                    and hmac.compare_digest(request.form.get('code_admin', ''), bootstrap_token)
                ) if needs_bootstrap else True
                if not user or not user.get('actif') or user.get('mot_de_passe_hash'):
                    error='Activation impossible. Vérifie ton accès ou contacte un administrateur.'
                elif needs_bootstrap and not bootstrap_ok:
                    error='Activation ADMIN non autorisée : vérifie le compte configuré dans Render et son code de mise en service.'
                else:
                    # Protection contre deux activations concurrentes; la condition sur hash est évaluée en DB.
                    result=db_request('PATCH','utilisateurs_esi',
                        'id=eq.'+quote(str(user['id']),safe='')+'&mot_de_passe_hash=is.null',
                        {'mot_de_passe_hash':generate_password_hash(passwd,method='scrypt'),
                         'changement_obligatoire':False,'updated_at':datetime.now(timezone.utc).isoformat()},
                        prefer='return=representation') or []
                    if result:
                        audit('account_activated',email)
                        done=True
                    else:error='Compte déjà activé. Utilise la connexion classique.'
        body='''<form class="card" method="post"><h1>Première connexion</h1>
        <p>Compte déjà autorisé : définis ton mot de passe personnel.</p>
        <p class="error">Attention : l'identité liée à l'adresse e-mail n'est pas vérifiée automatiquement.</p>
        {% if done %}<p>Compte activé. <a href="/login">Se connecter</a></p>
        {% else %}<input type="hidden" name="csrf" value="{{csrf}}">
        <label>Adresse e-mail</label><input type="email" name="email" maxlength="254" required>
        <label>Choisir mon mot de passe</label><input name="password" type="password" minlength="10" maxlength="128" autocomplete="new-password" required>
        <label>Confirmer le mot de passe</label><input name="confirm" type="password" minlength="10" maxlength="128" autocomplete="new-password" required>
        <label>Code de mise en service (premier ADMIN uniquement)</label>
        <input name="code_admin" type="password" autocomplete="off" placeholder="Laisser vide pour les autres utilisateurs">
        <p class="muted">Pour le compte ADMIN initial indiqué dans Render, utiliser ESI_BOOTSTRAP_TOKEN. Ne communique jamais ce code.</p>
        <button>ACTIVER MON COMPTE</button>{% if error %}<p class="error">{{error}}</p>{% endif %}
        {% endif %}<p><a href="/login">Retour</a></p></form>'''
        return render_template_string('<!doctype html><html lang="fr"><meta charset="utf-8">'+STYLE+body+'</html>',csrf=public_csrf(),error=error,done=done)

    @app.route('/demander-acces',methods=['GET','POST'])
    def esi_request_access():
        if not AUTH_ENABLED:return redirect('/demandeur')
        done=False;error=''
        if request.method=='POST':
            public_post_allowed('request')
            email=request.form.get('email','').strip().lower()
            if not valid_email(email):error='Adresse e-mail invalide.'
            else:
                target=find_user(email)
                kind='REINITIALISATION' if target else 'CREATION'
                # Éviter les doublons (l'unicité est aussi contrôlée en PostgreSQL).
                pending=db_request('GET','utilisateurs_esi_demandes',
                    'select=id&email=eq.'+quote(email,safe='')+'&type=eq.'+kind+'&statut=eq.EN_ATTENTE&limit=1') or []
                if not pending:
                    try:
                        db_request('POST','utilisateurs_esi_demandes','',{
                            'email':email,'type':kind,'commentaire':request.form.get('commentaire','').strip()[:400]},
                            prefer='return=minimal')
                    except Exception:
                        # Concurrence entre requêtes : la contrainte UNIQUE peut rejeter un doublon.
                        app.logger.exception('Demande non enregistrée')
                        error='Impossible de transmettre la demande pour le moment.'
                if not error:done=True
        body='''<form class="card" method="post"><h1>Demande d'accès</h1>
        {% if done %}<p>Demande prise en compte. Un administrateur pourra l'examiner dans ESI TICKETS.</p>
        {% else %}<p>Nouvel utilisateur ou mot de passe perdu : dépose une demande pour les administrateurs.</p>
        <input type="hidden" name="csrf" value="{{csrf}}"><label>Adresse e-mail</label>
        <input name="email" type="email" required maxlength="254">
        <label>Commentaire (facultatif)</label><input name="commentaire" maxlength="400">
        <button>ENVOYER LA DEMANDE</button>{% if error %}<p class="error">{{error}}</p>{% endif %}
        {% endif %}<p><a href="/login">Retour</a></p></form>'''
        return render_template_string('<!doctype html><html lang="fr"><meta charset="utf-8">'+STYLE+body+'</html>',csrf=public_csrf(),error=error,done=done)

    @app.route('/administrateur', methods=['GET'])
    def esi_admin_dashboard():
        if not AUTH_ENABLED:abort(404)
        user=current_user()
        if not user or user['profil']!='ADMIN':abort(403)
        users=db_request('GET','utilisateurs_esi',
            'select=id,nom,prenom,email,profil,actif,mot_de_passe_hash&email=not.like.*@archive-esi.invalid&order=nom.asc&limit=2000') or []
        pending=db_request('GET','utilisateurs_esi_demandes',
            'select=id,email,type,statut,commentaire,created_at&statut=eq.EN_ATTENTE&order=created_at.desc&limit=200') or []
        page = """<!doctype html><html lang="fr"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Administration ESI TICKETS</title><link rel="icon" href="/static/logo.png"><style>
        *{box-sizing:border-box}body{margin:0;background:linear-gradient(180deg,#e0f2fe,#f1f5f9 220px);font-family:Arial,sans-serif;color:#1e293b}.wrap{max-width:1400px;margin:0 auto;padding:32px 18px 60px}.hero{background:#fff;border:1px solid #e2e8f0;border-radius:30px;overflow:hidden;box-shadow:0 8px 30px #0f172a10}.header{display:flex;align-items:center;gap:16px;flex-wrap:wrap;padding:22px 24px;border-bottom:1px solid #e2e8f0}.header img{height:70px;width:98px;object-fit:contain}.header h1{font-size:34px;margin:2px 0}.eyebrow{font-weight:700;font-size:13px;color:#0284c7;letter-spacing:.08em}.muted{font-size:13px;color:#64748b}.header-actions{display:flex;gap:9px;flex-wrap:wrap;margin-left:auto}.btn,button{display:inline-flex;align-items:center;justify-content:center;text-decoration:none;cursor:pointer;padding:12px 16px;font:700 14px Arial,sans-serif;background:white;color:#1e293b;border:1px solid #e2e8f0;border-radius:16px}.btn.primary,button.primary{background:#0ea5e9;border-color:#0ea5e9;color:white}.body{padding:24px;display:grid;gap:22px}.stats{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:14px}.stat,.card{border:1px solid #e2e8f0;border-radius:24px;padding:22px;background:white}.stat strong{display:block;font-size:30px;margin:6px 0}.warn{color:#b91c1c}.card h2{margin:0 0 17px;font-size:20px}.tile-actions{display:flex;gap:10px;flex-wrap:wrap}.fields{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:12px}.field{display:grid;gap:7px}.field label{font-size:13px;font-weight:700;color:#475569}.field input,.field select,td select{background:#eaf6ff;border:1px solid #e2e8f0;padding:12px;border-radius:13px;font:14px Arial,sans-serif;width:100%}.field.full{grid-column:1/-1}.tablewrap{overflow:auto}table{width:100%;border-collapse:collapse;font-size:13px}td,th{padding:11px 10px;border-bottom:1px solid #e2e8f0;text-align:left;vertical-align:middle}th{background:#f1f5f9}tr.user-activated td{background:#dcfce7;color:#14532d}tr.user-activated td .link{color:#166534}tr.user-activated:hover td{background:#bbf7d0}.actionform{display:flex;gap:8px;align-items:center;flex-wrap:wrap}.actionform select{width:auto;min-width:130px}.actionform button{font-size:12px;padding:9px 12px}.actionform .accept{color:white;background:#0284c7;border-color:#0284c7}.actionform .reject{background:#f1f5f9}.link{color:#0284c7;font-weight:700}@media(max-width:750px){.wrap{padding:12px}.stats,.fields{grid-template-columns:1fr}.body{padding:14px}.header h1{font-size:26px}.header-actions{margin-left:0}}
        </style></head><body><div class="wrap"><main class="hero"><header class="header"><img src="/static/logo.png" alt="ESI"><div><div class="eyebrow">ESI TICKETS</div><h1>ADMINISTRATEUR</h1><div class="muted">Gestion des utilisateurs et pilotage de l'activité</div></div><div class="header-actions"><a href="/demandeur" class="btn">RETOUR</a></div></header><div class="body">
        <section class="stats"><div class="stat">Comptes utilisateurs<strong>{{users|length}}</strong><span class="muted">Collaborateurs enregistrés</span></div><div class="stat">Demandes en attente<strong class="{{'warn' if pending else ''}}">{{pending|length}}</strong><span class="muted">À examiner par un administrateur</span></div></section>
        <section class="card"><h2>Outils d'administration</h2><div class="tile-actions"><a href="/admin/utilisateurs" class="btn primary">GÉRER LES UTILISATEURS</a><a href="/reporting" class="btn primary">REPORTING</a><a href="/cleaner" class="btn primary">CLEANER</a><a href="/agent-pymo" class="btn primary">ESPACE AGENT PYMO</a><a href="/client-pymo" class="btn primary">ESPACE CLIENT PYMO</a><a href="#demandes" class="btn">DEMANDES D'ACCÈS ({{pending|length}})</a><a href="/admin/journal" class="btn">JOURNAL D'ACTIVITÉ</a></div></section>
        <section class="card"><h2>Créer un utilisateur</h2><form method="post" action="/administrateur/creer" class="fields"><input type="hidden" name="csrf" value="{{csrf}}"><div class="field"><label>Nom</label><input name="nom" maxlength="100" required></div><div class="field"><label>Prénom</label><input name="prenom" maxlength="100"></div><div class="field"><label>Adresse e-mail</label><input name="email" type="email" maxlength="254" required></div><div class="field"><label>Profil</label><select name="profil"><option>DEMANDEUR</option><option>GESTIONNAIRE</option><option>CAISSERIE</option><option>ADMIN</option><option>OPERATEUR</option><option value="AGENT_PYMO">AGENT PYMO</option><option value="CLIENT_PYMO">CLIENT PYMO</option></select></div><div class="field full"><button class="primary">CRÉER L'UTILISATEUR</button></div></form></section>
        <section class="card" id="demandes"><h2>Demandes d'accès en attente</h2><div class="tablewrap"><table><thead><tr><th>Date</th><th>Adresse e-mail</th><th>Nature</th><th>Action</th></tr></thead><tbody>{% for d in pending %}<tr><td>{{d.created_at}}</td><td>{{d.email}}</td><td>{{d.type}}</td><td><form method="post" action="/administrateur/traiter" class="actionform"><input type="hidden" name="csrf" value="{{csrf}}"><input type="hidden" name="id" value="{{d.id}}">{% if d.type=='CREATION' %}<select name="profil"><option>DEMANDEUR</option><option>GESTIONNAIRE</option><option>CAISSERIE</option><option>ADMIN</option><option>OPERATEUR</option><option value="AGENT_PYMO">AGENT PYMO</option><option value="CLIENT_PYMO">CLIENT PYMO</option></select>{% endif %}<button name="decision" class="accept" value="ACCEPTEE">Accepter</button><button name="decision" class="reject" value="REFUSEE">Refuser</button></form></td></tr>{% else %}<tr><td colspan="4">Aucune demande en attente.</td></tr>{% endfor %}</tbody></table></div></section>
        <section class="card"><h2>Utilisateurs</h2><div class="tablewrap"><table><thead><tr><th>Nom</th><th>E-mail</th><th>Profil</th><th>État</th><th>Action</th></tr></thead><tbody>{% for u in users %}<tr class="{{'user-activated' if u.actif and u.mot_de_passe_hash else ''}}"><td>{{u.nom}} {{u.prenom}}</td><td>{{u.email}}</td><td>{{u.profil}}</td><td>{{'Actif' if u.actif else 'Suspendu'}} · {{'Activé' if u.mot_de_passe_hash else 'À activer'}}</td><td><a href="/admin/utilisateurs" class="link">MODIFIER</a>{% if u.id|string != admin_id %}<form method="post" action="/admin/utilisateurs/supprimer" style="display:inline-block;margin:4px" onsubmit="return confirm('Supprimer cet accès ? Le compte sera archivé, son historique conservé et son adresse e-mail libérée.');"><input type="hidden" name="csrf" value="{{csrf}}"><input type="hidden" name="id" value="{{u.id}}"><button type="submit" class="mini" style="background:#fee2e2;color:#991b1b;border:1px solid #fecaca;padding:6px 9px;margin:0;font-size:12px">SUPPRIMER</button></form>{% endif %}</td></tr>{% endfor %}</tbody></table></div></section></div></main></div></body></html>"""
        return render_template_string(page, users=users, pending=pending, csrf=csrf(), admin_id=str(user['id']))

    @app.route('/administrateur/creer',methods=['POST'])
    def esi_admin_create_direct():
        check_admin_post()
        email=request.form.get('email','').strip().lower()
        role=request.form.get('profil','DEMANDEUR')
        if not valid_email(email) or role not in ROLES:abort(400)
        if find_user(email):abort(409,'Ce compte existe déjà')
        db_request('POST','utilisateurs_esi','',{
            'nom':request.form.get('nom','').strip()[:100],
            'prenom':request.form.get('prenom','').strip()[:100],
            'email':email,'profil':role,'actif':True,
            'mot_de_passe_hash':None,'changement_obligatoire':False},prefer='return=minimal')
        audit('user_created_direct',email)
        return redirect('/administrateur')

    @app.route('/administrateur/traiter',methods=['POST'])
    def esi_admin_review():
        admin=check_admin_post()
        decision=request.form.get('decision','')
        role=request.form.get('profil','DEMANDEUR')
        if decision not in ('ACCEPTEE','REFUSEE') or role not in ROLES:abort(400)
        rid=request.form.get('id','')
        found=db_request('GET','utilisateurs_esi_demandes',
            'select=id,email,type,statut&id=eq.'+quote(str(rid),safe='')+'&statut=eq.EN_ATTENTE&limit=1') or []
        if not found:abort(404)
        req=found[0]
        if decision=='ACCEPTEE':
            existing=find_user(req['email'])
            if req['type']=='CREATION':
                if existing:abort(409,'Compte déjà présent')
                db_request('POST','utilisateurs_esi','',{
                    'email':req['email'],'profil':role,'actif':True,
                    'mot_de_passe_hash':None,'changement_obligatoire':False},prefer='return=minimal')
            elif req['type']=='REINITIALISATION':
                if not existing:abort(404)
                # L'admin a vérifié l'identité par un canal indépendant.
                db_request('PATCH','utilisateurs_esi','id=eq.'+quote(str(existing['id']),safe=''),{
                    'mot_de_passe_hash':None,'changement_obligatoire':False,
                    'updated_at':datetime.now(timezone.utc).isoformat()},prefer='return=minimal')
        db_request('PATCH','utilisateurs_esi_demandes',
            'id=eq.'+quote(str(rid),safe='')+'&statut=eq.EN_ATTENTE',
            {'statut':decision,'traite_par':str(admin['id']),
             'traite_at':datetime.now(timezone.utc).isoformat()},prefer='return=minimal')
        audit('access_request_'+decision,req['email'],req['type'])
        return redirect('/administrateur')

    # Replace historic login URL only when enabled. Existing handler remains in legacy mode.
    legacy_view = app.view_functions.get('login')
    if legacy_view and AUTH_ENABLED:
        app.view_functions['login'] = auth_login

    return {'find_user':find_user,'current_user':current_user,'audit':audit}


