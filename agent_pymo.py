"""Espace Agent PYMO : routes indépendantes, données filtrées et actions limitées."""
from datetime import datetime, timezone
from zoneinfo import ZoneInfo
from urllib.parse import quote
import json, hmac, secrets, uuid, re
from flask import Blueprint, abort, current_app, g, jsonify, render_template, redirect, request, session, url_for, flash, get_flashed_messages
from pymo_scope import clean, is_pymo, norm, first, obj, matches_ticket, ticket_summary, agenda_key, valid_date

bp = Blueprint('agent_pymo', __name__, url_prefix='/agent-pymo')
ROLES = ('AGENT_PYMO','GESTIONNAIRE','DEMANDEUR','ADMIN')
TITLES = {'arrival':"Avis d’arrivée",'pickup':"Avis d’enlèvement",'exit':"Bon de sortie",'packing':"Colisage"}
ACTIONS = {'reception':'Réception','sortie':'Bon de sortie','emballage':'Emballage / Déballage','colisage':'Colisage'}
ARTICLE_FIELDS=('esi_id','reference','reference_affichee','description','dossier','projet','charge_projet','categorie_metier','lieu_stockage','statut_logistique','longueur_cm','largeur_cm','hauteur_cm','poids_kg','ref_caisse','dernier_colis')

def ns(): return current_app.extensions['agent_pymo_ns']
def db(*a, **kw): return ns()['supabase_rest_request'](*a, **kw)
def pages(table,query): return ns()['_reporting_paginated_rows'](table,query)
def q(v): return quote(clean(v),safe='')
def today(): return datetime.now(ZoneInfo('Europe/Paris')).date().isoformat()
def user(): return g.esi_user
def csrf(): return session.setdefault('esi_csrf',secrets.token_urlsafe(32))
def fullname(): return ' '.join(filter(None,[clean(user().get('prenom')),clean(user().get('nom'))])) or user().get('email','Agent PYMO')
def error(msg, status=400): return jsonify(ok=False,error=msg),status

@bp.before_request
def guard():
    # Le webhook seul est protégé par signature, et non par session/CSRF.
    if request.endpoint=='agent_pymo.trello_webhook' and request.method in ('HEAD','POST'): return None
    if not getattr(g,'esi_user',None) or user().get('profil') not in ROLES: abort(403)
    if request.method not in ('GET','HEAD','OPTIONS'):
        supplied=request.headers.get('X-ESI-CSRF') or request.form.get('csrf') or ''
        if not hmac.compare_digest(supplied,csrf()): abort(403)

@bp.after_request
def private(response):
    response.headers['Cache-Control']='private, no-store'
    response.headers['X-Content-Type-Options']='nosniff'
    return response

def all_movement_tickets():
    # Restrict the query by type, then filter exactly by client; no child files/fiche prices loaded.
    modules=['Avis d\'arrivée','Avis d’arrivée',"Demande d'enlèvement","Demande d’enlèvement","Demande d'enlevement",'Sortie de stock','Mise en caisse']
    cond=','.join(q('"'+m+'"') for m in modules)
    rows=pages('tickets','select=*&module=in.('+cond+')&order=created_at.desc,id.asc')
    return [t for row in rows if matches_ticket(t:=ns()['_ticket_from_db_row'](row))]

def dossier_format(dossier):
    dossier=clean(dossier)
    if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9 _./-]{0,59}',dossier):
        raise ValueError('N° de dossier invalide.')
    return dossier

def dossier_rows(dossier):
    return list(pages('articles','select=*&dossier=eq.'+q(dossier)+'&order=article_no.asc,esi_id.asc'))

def assert_pymo_dossier(dossier, allow_new=False):
    """Fail closed for mixed/unknown existing dossiers; no authorisation based on a client text input."""
    dossier=dossier_format(dossier)
    rows=dossier_rows(dossier)
    if rows and any(not is_pymo(a.get('client')) for a in rows):
        raise ValueError('Dossier hors périmètre PYMO ou à vérifier par un gestionnaire.')
    # Existing tickets can establish ownership before the first article. Reject explicit conflicts.
    ticket_rows=list(pages('tickets','select=*&dossier=eq.'+q(dossier)+'&order=id.asc'))
    from pymo_scope import ticket_client
    known=[ticket_client(ns()['_ticket_from_db_row'](r)) for r in ticket_rows]
    if any(v and not is_pymo(v) for v in known):
        raise ValueError('Dossier hors périmètre PYMO ou à vérifier par un gestionnaire.')
    if not rows and not any(is_pymo(v) for v in known):
        if not allow_new or ticket_rows:
            raise ValueError('Dossier PYMO non identifié. Vérifiez le numéro.')
    return rows

def public_article(row):
    a=ns()['_article_row_to_public'](row)
    return {k:a.get(k) for k in ARTICLE_FIELDS}

def scoped_ids(rows, values, category=None):
    values=list(dict.fromkeys(clean(x) for x in values if clean(x)))
    if not values or len(values)>500: raise ValueError('Sélectionnez entre 1 et 500 éléments.')
    indexed={clean(a.get('esi_id')):a for a in rows}
    for v in values:
        row=indexed.get(v)
        if not row or not is_pymo(row.get('client')):
            raise ValueError('Un élément sélectionné est hors périmètre du client.')
        a=public_article(row)
        if category and a['categorie_metier'] not in category:
            raise ValueError('Type d’élément incompatible.')
        if any(s in norm(a.get('statut_logistique')) for s in ('sorti','annul')):
            raise ValueError('Un élément sélectionné est indisponible.')
    return values

def native_ticket(form, kind):
    # Same native workflow, with a server-built whitelist, never a forwarded browser form.
    # No uploads or other generic ticket fields are accepted here.
    result=current_app.make_response(ns()['api_create_ticket'](form_override=form))
    data=result.get_json(silent=True) or {}
    if result.status_code>=400 or not data.get('ok'):
        # Don't return raw backend errors that might contain non-PYMO data.
        if data.get('id'):
            return error('Ticket créé mais opération incomplète. Prévenez le gestionnaire : '+clean(data['id']),409)
        return error('Création non confirmée. Vérifiez le planning avant de réessayer.',409)
    return jsonify(ok=True,id=data.get('id'),message=kind+' créé.')

def page(**context):
    return render_template('agent_pymo.html',csrf=csrf(),user_name=fullname(),today=today(),
                           titles=TITLES,actions=ACTIONS,**context)

@bp.get('')
def home():
    try:
        tickets=all_movement_tickets()
        summaries=[s for t in tickets if (s:=ticket_summary(t,today()))]
        from pymo_reception import pending_arrivals
        arrivals=pending_arrivals(tickets,today())
        pickups=sorted((s for s in summaries if s['kind']=='pickup' and not s['complete']),key=agenda_key)
        recent=sorted((s for s in summaries if s['kind'] in ('exit','packing') and not s['complete']),key=agenda_key)
    except Exception:
        current_app.logger.exception('Planning Agent PYMO indisponible')
        arrivals=[];pickups=[];recent=[];planning_error=True
    else: planning_error=False
    try:
        fields='select=id,dossier,action,date_prevue,notes,statut,agent_nom,updated_by_nom,created_at,esi_ids'
        tasks=list(pages('esi_pymo_actions',fields+'&statut=neq.'+q('Terminé')+'&order=date_prevue.asc,created_at.desc,id.asc'))
        tasks.extend(db('GET','esi_pymo_actions',fields+'&statut=eq.'+q('Terminé')+'&order=created_at.desc,id.asc&limit=20') or [])
        tasks_error=False
    except Exception:
        current_app.logger.exception('Actions Agent PYMO indisponibles')
        tasks=[]; tasks_error=True
    from pymo_trello_workflow import enabled as trello_enabled
    return page(view='home',arrivals=arrivals,pickups=pickups,recent=recent,tasks=tasks,planning_error=planning_error,tasks_error=tasks_error,trello_work_enabled=trello_enabled())

@bp.route('/trello', methods=['GET', 'POST'])
def trello_diagnostic():
    # Diagnostic réservé à l'administration. Le garde du blueprint impose aussi le CSRF.
    if user().get('profil') != 'ADMIN': abort(403)
    from trello_pymo import configuration, ReadOnlyTrello, TrelloError
    config=configuration()
    preview=None
    message=''
    status=200
    if request.method=='POST':
        try:
            preview=ReadOnlyTrello().preview()
        except TrelloError as exc:
            message=str(exc)
            status=503
        except Exception:
            # Ne jamais enregistrer une exception susceptible de contenir des secrets.
            message='Diagnostic Trello indisponible. Réessayez dans quelques instants.'
            status=503
    return page(view='trello',trello_config=config,trello_preview=preview,trello_error=message),status

TRELLO_MANAGERS = ('ADMIN','AGENT_PYMO','GESTIONNAIRE')

def trello_role(*, write=False):
    role = user().get('profil')
    if role not in ROLES or (write and role not in TRELLO_MANAGERS): abort(403)
    from pymo_trello_workflow import enabled
    if not enabled(): abort(403)
    return role in TRELLO_MANAGERS

@bp.get('/trello/demandes')
def trello_work():
    can_manage = trello_role()
    from pymo_trello_workflow import TABLE, HOOK_TABLE, board_filter, board_key, KINDS, STATUS_LABEL, get_hook, write_enabled
    cards=[]; load_error=False; overflow=False; hook_state=None; column_counts={}; history_page=1
    try: history_page=max(1,min(1000,int(request.args.get('history_page','1'))))
    except (ValueError,TypeError):pass
    try:
        common='select=*&'+board_filter()
        cards=db('GET',TABLE,common+'&status=in.(a_faire,en_cours)&order=trello_position.asc.nullslast,ticket_no.asc&limit=501',timeout=6) or []
        overflow=len(cards)>500;cards=cards[:500]
        cards.extend(db('GET',TABLE,common+'&status=eq.termine&order=trello_position.asc.nullslast,ticket_no.desc&limit=50&offset='+str((history_page-1)*50),timeout=6) or [])
        column_counts=db('POST','rpc/esi_pymo_trello_counts','',{'p_board_key':board_key()},timeout=6) or {}
        if not isinstance(column_counts,dict):raise ValueError('Compteurs Trello non confirmés')
        if user().get('profil')=='ADMIN':
            hooks=db('GET',HOOK_TABLE,'select=registration_state,registration_error,callback_url&limit=10',timeout=6) or []
            from pymo_trello_workflow import callback_url
            try:hook_state=next((x for x in hooks if x.get('callback_url')==callback_url()),None)
            except Exception:hook_state=None
    except Exception:
        load_error=True
    selected=clean(request.args.get('tab'))
    if selected not in STATUS_LABEL:selected='a_faire'
    counts={'a_faire':sum(int(column_counts.get(k,0)) for k in ('a_faire','etiquettes','depart','arrivee')),
            'en_cours':int(column_counts.get('en_cours',0)),
            'termine':int(column_counts.get('termine',0))}
    if load_error:counts={status:sum(c['status']==status for c in cards) for status in STATUS_LABEL}
    return page(view='trello_work',trello_can_manage=can_manage,trello_write_enabled=write_enabled(),trello_cards=cards,trello_counts=counts,trello_status=STATUS_LABEL,trello_tab=selected,trello_column_counts=column_counts,trello_history_page=history_page,trello_kinds=KINDS,trello_load_error=load_error,trello_overflow=overflow,trello_messages=get_flashed_messages(with_categories=True),trello_hook_state=hook_state,trello_latest=max([int(c['ticket_no']) for c in cards]+[0]))

@bp.get('/trello/demandes/nouvelles')
def trello_new():
    trello_role()
    from pymo_trello_workflow import TABLE,board_filter
    try:
        after=max(0,min(int(request.args.get('after','0')),2**63-1))
        found=db('GET',TABLE,'select=ticket_no&'+board_filter()+'&status=eq.a_faire&ticket_no=gt.'+str(after)+'&limit=1',timeout=6) or []
        return jsonify(new=bool(found))
    except Exception:return jsonify(new=False),503

@bp.post('/trello/demandes/importer')
def trello_import():
    trello_role(write=True)
    from pymo_trello_workflow import Gateway,reconcile,TrelloError
    paged=request.form.get('paged')=='1'
    try:
        before=clean(request.form.get('before')) or None
        _,records,cursor,scanned=Gateway().read_page(before)
        n=reconcile(db,records)
        if paged:return jsonify(ok=True,cursor=cursor,scanned=scanned,imported=n)
        flash(f'{len(records)} demande(s) rapprochée(s).'+(' Actualisation partielle : utilisez le bouton avec JavaScript pour poursuivre.' if cursor else ''),'warning' if cursor else 'ok')
    except TrelloError as e:
        if paged:return error(str(e),409)
        flash(str(e),'warning')
    except Exception:
        if paged:return error('Import non confirmé. Vérifiez la migration Supabase.',503)
        flash('Import non confirmé. Vérifiez la migration Supabase.','warning')
    return redirect(url_for('agent_pymo.trello_work',tab=request.form.get('tab','a_faire')))

@bp.post('/trello/demandes/<card_id>/agir')
def trello_act(card_id):
    trello_role(write=True)
    from pymo_trello_workflow import get_entry,move_column,sync_entry,qualified,use_trello_status,TrelloError,write_enabled
    action=clean(request.form.get('action')); tab=clean(request.form.get('tab'))
    try:
        if not get_entry(db,card_id):
            flash('Demande inconnue.','warning');return redirect(url_for('agent_pymo.trello_work',tab=tab))
        revision=int(request.form.get('revision','-1'))
        if action=='qualify':
            qualified(db,card_id,clean(request.form.get('kind')),revision);flash('Type de demande enregistré.','ok')
        elif action=='move':
            row=move_column(db,card_id,clean(request.form.get('status')),revision,clean(request.form.get('target_column')),fullname())
            if write_enabled():
                ok=sync_entry(db,card_id)
                flash('Statut ESI enregistré et carte Trello actualisée.' if ok else 'Statut ESI enregistré. Trello reste à resynchroniser.','ok' if ok else 'warning')
            else:
                flash('Statut ESI enregistré. Tableau Trello inchangé.','ok')
        elif action=='use_trello':
            use_trello_status(db,card_id,revision);flash('Statut Trello repris dans ESI. Aucune carte Trello modifiée.','ok')
        elif action=='retry':
            ok=sync_entry(db,card_id);flash('Carte Trello resynchronisée.' if ok else 'Trello non confirmé. Réessayez.','ok' if ok else 'warning')
        else:abort(400)
    except (ValueError,TrelloError) as e:flash(str(e) if isinstance(e,TrelloError) else 'Données invalides.','warning')
    except Exception:flash('Action non confirmée. Actualisez pour vérifier le statut ESI.','warning')
    return redirect(url_for('agent_pymo.trello_work',tab=tab))

@bp.post('/trello/webhook/installer')
def trello_install_hook():
    trello_role(write=True)
    if user().get('profil')!='ADMIN':abort(403)
    from pymo_trello_workflow import prepare_registration,perform_registration,TrelloError
    try:
        from threading import Thread
        fn=ns()['supabase_rest_request']
        claim=prepare_registration(fn)
        if claim:
            Thread(target=perform_registration,args=(fn,claim),daemon=True).start()
            flash('Installation lancée. Actualisez cette page dans quelques secondes pour vérifier le statut.','ok')
        else:flash('Un webhook a déjà été enregistré pour PYMO.','ok')
    except TrelloError as e:flash(str(e),'warning')
    except Exception:flash('Installation non confirmée. Vérifiez les paramètres et la table de suivi.','warning')
    return redirect(url_for('agent_pymo.trello_work'))

@bp.route('/trello/webhook',methods=['HEAD','POST'])
def trello_webhook():
    from pymo_trello_workflow import enabled,verify_hook,webhook_event
    if request.method=='HEAD':return '',200
    if not enabled():return '',200
    if request.content_length is not None and request.content_length>262144:return '',413
    body=request.stream.read(262145)
    if len(body)>262144:return '',413
    if not verify_hook(body,request.headers.get('X-Trello-Webhook','')):return '',403
    try:
        data=json.loads(body);webhook_event(db,data)
    except (ValueError,TypeError):return '',400
    except Exception:return '',503  # Trello pourra réessayer; aucune clé ou réponse brute journalisée.
    return '',200

@bp.get('/avis/<ticket_id>')
def detail(ticket_id):
    t=ns()['load_ticket'](ticket_id)
    if not t or not matches_ticket(t): abort(404)
    s=ticket_summary(t,today())
    if not s: abort(404)
    return page(view='detail',event=s)

@bp.get('/avis/<ticket_id>/pdf')
def arrival_pdf(ticket_id):
    t,_=scoped_arrival(ticket_id)
    if norm(t.get('status')).startswith('annul'): abort(409)
    from io import BytesIO
    from pathlib import Path
    from flask import send_file
    from avis_arrivee_pdf import build_avis_arrivee_pdf
    pdf=build_avis_arrivee_pdf(t,Path(current_app.static_folder)/'logo.png')
    return send_file(BytesIO(pdf),mimetype='application/pdf',download_name='Avis-arrivee-'+ticket_id+'.pdf')

@bp.get('/action/<action>')
def action_page(action):
    if action not in ACTIONS: abort(404)
    if action=='reception':
        if request.args.get('nouveau')=='1':
            return redirect(url_for('agent_pymo.common_arrival_new',dossier=clean(request.args.get('dossier'))[:60]))
        return redirect(url_for('agent_pymo.arrival_queue'))
    return page(view='action',action=action,dossier=clean(request.args.get('dossier'))[:60])

@bp.get('/articles')
def article_page():
    return page(view='articles',dossier=clean(request.args.get('dossier'))[:60])

@bp.get('/api/articles')
def articles():
    dossier=clean(request.args.get('dossier'))
    term=clean(request.args.get('q'))[:150]
    if dossier:
        try: dossier=dossier_format(dossier)
        except ValueError as exc: return error(str(exc))
    query='select=*&client=ilike.PYMO&order=article_no.desc,esi_id.asc'
    if dossier: query+='&dossier=eq.'+q(dossier)
    # search_text is maintained by current article paths; only a safe projection is returned.
    if term:
        query+='&search_text=ilike.'+q('*'+term.replace('*','').replace('%','').replace('_','')+'*')
    try:
        offset=max(0,min(int(request.args.get('offset',0)),100000))
        rows=db('GET','articles',query+'&limit=100&offset='+str(offset)) or []
        return jsonify(items=[public_article(a) for a in rows if is_pymo(a.get('client'))],more=len(rows)==100)
    except Exception:
        current_app.logger.exception('Articles Agent PYMO')
        return error('Consultez de nouveau la base articles dans quelques instants.',503)

@bp.post('/api/action/<action>')
def create_action(action):
    if action not in ACTIONS: abort(404)
    if action=='reception': return error('Utilisez le formulaire commun de création d’avis d’arrivée.',409)
    if request.files: return error('Pièces jointes non prises en charge sur ce formulaire.')
    form=request.get_json(silent=True)
    if not isinstance(form,dict): return error('Données invalides.')
    try:
        dossier=dossier_format(form.get('dossier'))
        raw_date=clean(form.get('date'))
        date=valid_date(raw_date)
        if not date: raise ValueError('Date prévue obligatoire.')
        notes=clean(form.get('notes'))[:2500]
        rows=assert_pymo_dossier(dossier,allow_new=action=='reception')
        identity=ns()['_article_dossier_identity'](dossier)
        project=clean(form.get('projet'))[:250] or clean(identity.get('projet'))
        coordinator=clean(form.get('coordinateur'))[:150] or clean(identity.get('charge_projet')) or fullname()
        if action=='reception':
            if not project: raise ValueError('Projet obligatoire.')
            items=form.get('items')
            if not isinstance(items,list) or not 1<=len(items)<=100: raise ValueError('Ajoutez 1 à 100 lignes de réception.')
            clean_items=[]
            for item in items:
                if not isinstance(item,dict): raise ValueError('Ligne invalide.')
                description=clean(item.get('description'))[:250]
                reference=clean(item.get('reference'))[:150]
                if not description and not reference: raise ValueError('Référence ou désignation obligatoire.')
                try: qty=int(item.get('quantite',1))
                except (ValueError,TypeError): raise ValueError('Quantité invalide.')
                if not 1<=qty<=500: raise ValueError('Quantité invalide (1–500).')
                if item.get('esi_id'):
                    esi=scoped_ids(rows,[item['esi_id']],{'ARTICLE'})[0]
                    if qty!=1: raise ValueError('Un article ESI correspond à une unité.')
                    a=next(x for x in rows if x['esi_id']==esi)
                    reference=clean(a.get('reference'));description=clean(a.get('description'))
                    item_project=clean(a.get('projet')) or project
                    clean_items.append(dict(reference=reference,description=description,quantite=1,dossier=dossier,projet=item_project,esi_id=esi,esi_ids=[esi]))
                else:
                    clean_items.append(dict(reference=reference,description=description,quantite=qty,dossier=dossier,projet=project))
            if sum(i['quantite'] for i in clean_items)>500: raise ValueError('500 unités maximum par avis.')
            avis=dict(client='PYMO',dossier_ref=dossier,projet=project,coordinateur=coordinator,date_reception_prevue=date,
                      heure_reception_prevue=clean(form.get('heure'))[:5],items=clean_items,commentaire=notes)
            native=dict(module="Avis d'arrivée",dossier=dossier,preteur='PYMO',expo=project,objet=project,chargeProjet=coordinator,dateRdv=date,commentaire=notes,avisArrivee=json.dumps(avis,ensure_ascii=False))
            return native_ticket(native,'Avis d’arrivée')
        if action=='sortie':
            ids=form.get('esi_ids')
            if not isinstance(ids,list): raise ValueError('Sélection invalide.')
            ids=scoped_ids(rows,ids)
            typ=clean(form.get('type_sortie'))
            if typ not in ('Définitive','Temporaire'): raise ValueError('Type de sortie invalide.')
            payload=dict(dossier=dossier,client='PYMO',projet=project,charge_projet=coordinator,date_sortie_prevue=date,
                         heure_sortie=clean(form.get('heure'))[:5],type_sortie=typ,esi_ids=ids,destination=clean(form.get('destination'))[:250],notes=notes,
                         transporteur=clean(form.get('transporteur'))[:150],contact_destinataire=clean(form.get('contact'))[:150],reference_transport=clean(form.get('reference'))[:150])
            return native_ticket(dict(module='Sortie de stock',dossier=dossier,preteur='PYMO',sortieStock=json.dumps(payload,ensure_ascii=False)),'Bon de sortie')
        # Planning-only actions: don't declare that packing or unpacking happened before validation.
        typ=clean(form.get('type_action'))
        allowed=('Emballage','Déballage') if action=='emballage' else ('Colisage',)
        if typ not in allowed: raise ValueError('Type d’action invalide.')
        ids=form.get('esi_ids',[])
        if not isinstance(ids,list): raise ValueError('Sélection invalide.')
        ids=scoped_ids(rows,ids) if ids else []
        if not ids: raise ValueError('Sélectionnez au moins un élément.')
        record=dict(id=str(uuid.uuid4()),dossier=dossier,action=typ,date_prevue=date,notes=notes,esi_ids=ids,
                    agent_id=str(user()['id']),agent_nom=fullname(),statut='À faire')
        db('POST','esi_pymo_actions','',[record],prefer='return=minimal')
        return jsonify(ok=True,id=record['id'],message='Action planifiée.')
    except ValueError as exc: return error(str(exc))
    except Exception:
        current_app.logger.exception('Création action Agent PYMO')
        return error('Action non confirmée. Vérifiez avant de réessayer.',503)

@bp.post('/api/tache/<uuid:task_id>')
def change_task(task_id):
    data=request.get_json(silent=True) or {}
    old=clean(data.get('statut'))
    target={'À faire':'En cours','En cours':'Terminé'}.get(old)
    if not target: return error('Transition non autorisée.')
    try:
        rows=db('GET','esi_pymo_actions','select=*&id=eq.'+q(task_id)+'&limit=1') or []
        if not rows: abort(404)
        assert_pymo_dossier(rows[0]['dossier'])
        changed=db('PATCH','esi_pymo_actions','id=eq.'+q(task_id)+'&statut=eq.'+q(old),
                   {'statut':target,'updated_at':datetime.now(timezone.utc).isoformat(),'updated_by':str(user()['id']),'updated_by_nom':fullname()})
        if not changed: return error('Cette action a déjà été modifiée. Actualisez la page.',409)
        return jsonify(ok=True)
    except ValueError as exc: return error(str(exc))


def pymo_constat_queue():
    from pymo_constats import physical_receipts, receipt_queue
    receipts=physical_receipts(all_movement_tickets())
    ids=sorted({esi for r in receipts for esi in r['elements']})
    articles={}
    for start in range(0,len(ids),80):
        chunk=ids[start:start+80]
        query='select='+ns()['_ARTICLE_LIST_SELECT']+'&client=ilike.PYMO&esi_id=in.('+ns()['_in_filter'](chunk)+')&order=esi_id.asc'
        for raw in pages('articles',query):
            if is_pymo(raw.get('client')):
                a=ns()['_article_row_to_public'](raw)
                articles[clean(a.get('esi_id'))]=a
    reports=list(pages('esi_constats','select=id,client,dossier,statut,owner_id,created_at,target_esi,member_esi_ids,reception_ticket_id,reception_ref&client=ilike.PYMO&deleted_at=is.null&historical_pending=eq.false&order=id.asc')) if ids else []
    return receipt_queue(receipts,articles,reports,clean(user()['id']),user()['profil'] in ('ADMIN','GESTIONNAIRE'))

@bp.get('/constats')
def constat_receptions():
    try:
        queue=pymo_constat_queue()
    except Exception:
        current_app.logger.exception('Liste des réceptions à constater indisponible')
        return page(view='constat_receptions',receptions=[],queue_error=True),503
    return page(view='constat_receptions',receptions=[r for r in queue if r['pending'] or r['ongoing'] or r['unavailable']],queue_error=False)

def receipt_selection(ticket_id,ref):
    receipt=next((r for r in pymo_constat_queue() if r['ticket_id']==ticket_id and r['ref']==ref),None)
    if not receipt: abort(404)
    return receipt

@bp.get('/constats/reception')
def constat_reception():
    try:
        r=receipt_selection(clean(request.args.get('ticket')),clean(request.args.get('ref')))
    except RuntimeError:
        current_app.logger.exception('Réception pour constat indisponible')
        abort(503,'Actualisez la liste des réceptions.')
    return page(view='constat_reception',receipt=r)

@bp.route('/constats/nouveau',methods=['GET','POST'])
def constat_new():
    source=request.args if request.method=='GET' else request.form
    tid,ref,esi=(clean(source.get(k)) for k in ('ticket','ref','esi'))
    def changed():
        return redirect(url_for('agent_pymo.constat_reception',ticket=tid,ref=ref))
    try:
        r=receipt_selection(tid,ref)
        item=next((a for a in r['items'] if a['esi_id']==esi),None)
        if not item: abort(404)
        if item['state']=='ongoing' and item.get('resume_id'):
            return redirect(url_for('constats.detail',rid=item['resume_id']))
        if item['state']!='pending': return changed()
        # Establish ownership against the live dossier, not a browser-supplied client/dossier.
        assert_pymo_dossier(item['dossier'])
        if request.method=='GET':
            return page(view='constat_new',receipt=r,item=item)
        from esi_constats import dossier_items
        targets=dossier_items(item['dossier'],'PYMO')
        a=next((x for x in targets if x['esi_id']==esi and x['kind']==item['kind']),None)
        if not a: abort(409,'L’élément n’est plus disponible pour cette réception.')
        title=clean(request.form.get('titre'))[:250]
        if not title: abort(400,'Titre obligatoire.')
        location=clean(request.form.get('lieu'))[:250]
        valid={x['esi_id'] for x in targets if x['kind']=='ARTICLE'}
        rid=str(uuid.uuid4())
        record=dict(id=rid,owner_id=str(user()['id']),operateur=fullname(),client='PYMO',dossier=item['dossier'],
                    titre=title,lieu=location,target_esi=esi,target_kind=a['kind'],
                    target_label=' · '.join(filter(None,[esi,a['reference'],a['description']])),
                    member_esi_ids=[m for m in a['members'] if m in valid],
                    reception_ticket_id=tid,reception_ref=ref)
        try:
            db('POST','esi_constats','',[record])
        except RuntimeError as exc:
            # Unique index is the final protection against a simultaneous creation.
            if '23505' in str(exc): return changed()
            raise
        return redirect(url_for('constats.detail',rid=rid))
    except ValueError:
        abort(403,'Dossier PYMO non identifié.')
    except RuntimeError:
        current_app.logger.exception('Création du constat depuis réception indisponible')
        abort(503,'Création non confirmée. Actualisez la liste avant de réessayer.')


# Réception physique : routes dédiées aux profils autorisés dans le module PYMO.
from threading import RLock
_ARRIVAL_AGENT_LOCK=RLock()

@bp.get('/receptions')
def arrival_queue():
    from pymo_reception import pending_arrivals,arrival_info
    history=request.args.get('historique')=='1'
    try:
        tickets=all_movement_tickets()
        arrivals=[] if history else pending_arrivals(tickets,today())
        completed=[]
        for t in tickets:
            a=arrival_info(t)
            if not a: continue
            docs=active_arrival_documents(t)
            if not docs: continue
            summary=ticket_summary(t,today())
            completed.append(dict(summary,total=a['total'],received=a['received'],remaining=a['remaining'],
                                  dossiers=sorted({r['dossier'] for r in a['rows'] if r['dossier']}),
                                  document_count=len(docs),last_receipt=docs[0]['ref'],
                                  last_receipt_date=docs[0]['date'],receipt_refs=[d['ref'] for d in docs]))
        # Les dates enregistrées sont généralement ISO ; gérer également le format français historique.
        def receipt_date(entry):
            value=clean(entry['last_receipt_date'])
            for fmt in ('%Y-%m-%d','%d/%m/%Y'):
                try: return datetime.strptime(value[:10],fmt).date()
                except ValueError: pass
            return datetime.min.date()
        completed.sort(key=receipt_date,reverse=True)
    except Exception:
        current_app.logger.exception('Avis à réceptionner Agent PYMO')
        return page(view='arrival_queue',arrivals=[],completed=[],queue_error=True,history=history),503
    return page(view='arrival_queue',arrivals=arrivals,completed=completed,queue_error=False,history=history)

def general_reception():
    scope=request.args.get('espace','pymo')
    if scope not in ('pymo','esi'): abort(400)
    if scope=='esi' and user().get('profil') not in ('ADMIN','GESTIONNAIRE'): abort(403)
    return scope=='esi'

def scoped_arrival(ticket_id):
    from pymo_reception import arrival_info
    ticket=ns()['load_ticket'](ticket_id)
    info=arrival_info(ticket,all_clients=general_reception())
    if not info: abort(404)
    return ticket,info

def active_arrival_documents(ticket):
    records=ticket.get('receptionsAvisArrivee')
    if records is None: records=[ticket.get('receptionAvisArrivee')]
    cancelled={clean(obj(r).get('reference')) for r in (ticket.get('receptionsAvisArriveeAnnulees') or [])}
    result=[]
    for r in records if isinstance(records,list) else []:
        if not isinstance(r,dict) or r.get('annulee') or clean(r.get('reference')) in cancelled or not r.get('reference'): continue
        result.append(dict(ref=clean(r['reference']),date=first(r.get('date_reception'),r.get('receptionnee_le')),
                           documents=[dict(label=label,filename=clean(r.get(key))) for label,key in
                                      [('Bon de réception','bon_reception_filename'),('Étiquettes Articles','etiquettes_articles_filename'),('Étiquettes Pre-packings','etiquettes_colis_filename')] if r.get(key)]))
    return list(reversed(result))

@bp.get('/receptions/<ticket_id>')
def arrival_receive(ticket_id):
    ticket,info=scoped_arrival(ticket_id)
    from reception_article_details import FIELDS
    general=general_reception()
    from pymo_scope import ticket_data
    notice=ticket_data(ticket)
    items=notice.get('items') or []
    for row in info['rows']:
        item=items[row['index']]
        dims=[clean(item.get(k)) for k in ('longueur_cm','largeur_cm','hauteur_cm')]
        row['dimensions']=' × '.join(v or '—' for v in dims)+' cm' if any(dims) else ''
    return page(view='arrival_receive',arrival=info,sender=clean(obj(notice.get('expediteur')).get('nom')),event=ticket_summary(ticket,today(),all_clients=general),documents=active_arrival_documents(ticket),general_reception=general,article_fields=FIELDS)

@bp.get('/receptions/<ticket_id>/document/<filename>')
def arrival_document(ticket_id,filename):
    ticket,_=scoped_arrival(ticket_id)
    if filename not in {d['filename'] for r in active_arrival_documents(ticket) for d in r['documents']}: abort(404)
    # Interdit d'exposer une autre pièce gestionnaire (devis, prix, etc.).
    return ns()['_redirect_to_signed_file'](ticket_id,filename,'gestionnaire')

def prepare_arrival(ticket,info,data):
    from pymo_reception import selected_rows,digest
    if data.get('version')!=info['version']: raise ValueError('Cet avis a changé. Actualisez la page avant de continuer.')
    selected=selected_rows(info,data.get('items'))
    # Le circuit natif peut attribuer les ESI manquants de toutes les lignes.
    # Vérifier donc tous les dossiers du bon (y compris les dossiers secondaires).
    general=general_reception()
    def compatible(value): return clean(value).casefold()==info['client'].casefold()
    def scope_rows(d):
        if not general: return assert_pymo_dossier(d,allow_new=True)
        rows=dossier_rows(dossier_format(d))
        if any(not compatible(a.get('client')) for a in rows):
            raise ValueError('Dossier associé à un autre client ou à vérifier.')
        return rows
    scoped={d:scope_rows(d) for d in {info['dossier'],*(r['dossier'] for r in info['rows'])}}
    by_dossier={d:{clean(a.get('esi_id')):a for a in rows if compatible(a.get('client'))} for d,rows in scoped.items()}
    for row in info['rows']:
        for esi in row['ids']:
            existing=by_dossier[row['dossier']].get(esi)
            if not existing or public_article(existing)['categorie_metier']!='ARTICLE':
                raise ValueError('Un article de cet avis est hors dossier ou hors client.')
    parts_by_dossier={}
    for d,rows in scoped.items():
        by_parent={}
        for raw in rows:
            meta=ns()['_article_part_meta'](raw)
            if meta['parent_esi']: by_parent.setdefault(meta['parent_esi'],[]).append((meta,raw))
        parts_by_dossier[d]=by_parent
    units=[];part_specs=[];used_ids=set()
    for r in selected:
        d=r['dossier'];index=r['index'];qty=r['quantite_recue']
        for offset in range(qty):
            pos=r['received']+offset
            esi=r['ids'][pos] if pos<len(r['ids']) else ''
            raw=by_dossier[d].get(esi) if esi else None
            if esi and (not re.fullmatch(r'ESI-[A-Za-z0-9_-]+',esi) or not raw or public_article(raw)['categorie_metier']!='ARTICLE' or norm(raw.get('statut_logistique')).startswith('annul')):
                raise ValueError('Un article n’existe plus dans ce dossier. Demandez une vérification au gestionnaire.')
            if esi and esi in used_ids: raise ValueError('Un même N° ESI est présent plusieurs fois dans la sélection.')
            if esi: used_ids.add(esi)
            children=parts_by_dossier[d].get(esi,[]) if esi else []
            n=r['parts']
            if children:
                children=sorted(children,key=lambda x:x[0]['partie_index'])
                if not 2<=len(children)<=20 or [x[0]['partie_index'] for x in children]!=list(range(1,len(children)+1)) or n not in (1,len(children)):
                    raise ValueError('Composition en parties incohérente. Faites vérifier l’article.')
                n=len(children)
            elif n>1 and raw and (clean(raw.get('dernier_colis')) or ns()['_article_part_meta'](raw)['parent_esi']):
                raise ValueError('Un article déjà rattaché à un Pre-packing ou une partie ne peut pas être redécoupé ici.')
            if n>1: part_specs.append(dict(index=index,unit_offset=offset,total_parts=n))
            for part in (range(1,n+1) if n>1 else (0,)):
                child=children[part-1][1] if children else (raw if n==1 else None)
                eid=clean(child.get('esi_id')) if child else ''
                if child and (not re.fullmatch(r'ESI-[A-Za-z0-9_-]+',eid) or not compatible(child.get('client')) or public_article(child)['categorie_metier']!='ARTICLE' or norm(child.get('statut_logistique')).startswith('annul')):
                    raise ValueError('Partie indisponible ou hors périmètre du client.')
                if children and eid in used_ids: raise ValueError('Un article ou une partie est sélectionné deux fois.')
                if children and eid: used_ids.add(eid)
                from reception_article_details import initial_fields
                source=child or raw
                article=ns()['_article_row_to_public'](source) if source else dict((ticket.get('avisArrivee') or ticket.get('avis_arrivee') or {})['items'][index])
                fields=initial_fields(article)
                units.append(dict(key=f'{index}:{offset}:{part}',index=index,unit_offset=offset,part_index=part,dossier=d,
                                  esi_id=eid,description=fields['description'],reference=fields['reference'],project=r['projet'],part_total=n,
                                  fields=fields,statut_logistique=clean(child.get('statut_logistique')) if child else '',article_version=clean(source.get('updated_at')) if source else '',
                                  has_photo=bool((source.get('raw_json') or {}).get('photo_storage_path')) if source else False))
                if len(units)>500: raise ValueError('500 unités physiques maximum par réception.')
    # Identifier avec le même moteur les Pre-Packings existants qui doivent être réutilisés.
    for d in {u['dossier'] for u in units}:
        ids=[u['esi_id'] for u in units if u['dossier']==d and u['esi_id']]
        found=ns()['_existing_prepacking_assignment'](ids,d,strict_dossier=True)
        for ref,pp_esi in (found.get('colis_esi_by_ref') or {}).items():
            pp=by_dossier[d].get(pp_esi)
            if not pp or public_article(pp)['categorie_metier']!='PRE-PACKING':
                raise ValueError('Pre-packing existant hors périmètre du client.')
        for u in units:
            if u['dossier']==d:
                ref=(found.get('colis_by_esi') or {}).get(u['esi_id'],'')
                if ref and ref not in (found.get('colis_esi_by_ref') or {}): raise ValueError('Pre-packing sans N° ESI : vérification nécessaire.')
                u['prepacking']=ref
    native_items=[dict(index=r['index'],quantite_recue=r['quantite_recue'],projet=r['projet']) for r in selected]
    # Les quantités, projets, composition et rattachements existants sont figés pour la validation.
    token=digest([info['version'],native_items,units,part_specs])
    return native_items,units,part_specs,token

@bp.post('/api/receptions/<ticket_id>/preparer')
def arrival_prepare(ticket_id):
    data=request.get_json(silent=True)
    if not isinstance(data,dict): return error('Données invalides.')
    try:
        ticket,info=scoped_arrival(ticket_id)
        _,units,_,token=prepare_arrival(ticket,info,data)
        return jsonify(ok=True,units=units,plan=token)
    except ValueError as exc: return error(str(exc))
    except RuntimeError:
        current_app.logger.exception('Préparation réception PYMO')
        return error('Préparation indisponible. Actualisez la page.',503)

def physical_duplicate_review(info,units,changes):
    from article_duplicate_detection import load_index
    rows={u['key']:dict(u['fields'],**changes.get(u['key'],{}),
                        esi_id=u['esi_id'],dossier=u['dossier']) for u in units}
    # Ne pas confondre deux unités ou parties déjà prévues dans cet avis.
    excluded={esi for row in info['rows'] for esi in row['ids']}
    excluded.update(u['esi_id'] for u in units if u['esi_id'])
    return load_index(info['client']).review(rows,excluded,check_linked=True)

@bp.post('/api/receptions/<ticket_id>/correspondances')
def arrival_duplicates(ticket_id):
    from reception_article_details import validate_details
    data=request.get_json(silent=True)
    if not isinstance(data,dict): return error('Données invalides.')
    try:
        ticket,info=scoped_arrival(ticket_id)
        _,units,_,token=prepare_arrival(ticket,info,data)
        if data.get('plan')!=token: return error('La préparation a changé. Préparez à nouveau la réception.',409)
        changes=validate_details(units,data.get('article_details',{}))
        return jsonify(ok=True,**physical_duplicate_review(info,units,changes))
    except ValueError as exc: return error(str(exc))
    except Exception:
        current_app.logger.exception('Contrôle correspondances réception')
        return error('Contrôle des correspondances indisponible.',503)

@bp.post('/api/receptions/<ticket_id>/valider')
def arrival_validate(ticket_id):
    from pymo_reception import pack_assignments
    from reception_article_details import validate_details,validate_photos,display_snapshot
    try:
        data=json.loads(request.form.get('payload','')) if request.mimetype=='multipart/form-data' else request.get_json(silent=True)
    except (ValueError,TypeError): return error('Données invalides.')
    if not isinstance(data,dict): return error('Données invalides.')
    try:
        with _ARRIVAL_AGENT_LOCK:
            ticket,info=scoped_arrival(ticket_id)
            items,units,parts,token=prepare_arrival(ticket,info,data)
            if data.get('plan')!=token: return error('La préparation a changé. Vérifiez à nouveau les quantités et Pre-packings.',409)
            location=clean(data.get('lieu_stockage'))[:250]
            if not location: return error('Renseignez le lieu de stockage.')
            groups=data.get('groups')
            distribution=pack_assignments(units,groups,data.get('assignments'))
            changes=validate_details(units,data.get('article_details',{}))
            from article_duplicate_detection import require_review
            require_review(physical_duplicate_review(info,units,changes),data.get('duplicate_confirmation'))
            photos=validate_photos(units,request.files)
            display={u['key']:display_snapshot(u,changes.get(u['key'],{})) for u in units}
            payload=dict(receptionne_par=fullname(),lieu_stockage=location,numero_dossier=info['dossier'],
                         commentaire=clean(data.get('commentaire'))[:2500],items_reception=items,
                         nombre_colis=len(groups),colis_types=groups,colis_repartition=distribution,article_parts=parts)
            # Paramètres internes : reconstruits et vérifiés côté serveur.
            response=current_app.make_response(ns()['api_reception_avis_arrivee'](ticket_id,data_override=payload,reception_article_updates=changes,reception_article_display=display,reception_article_photos=photos,expected_client=info['client']))
            res=response.get_json(silent=True) or {}
            if response.status_code>=400 or not res.get('ok'):
                if response.status_code in (400,409):
                    return error(clean(res.get('error')) or 'Réception refusée. Vérifiez la préparation.',response.status_code)
                return error('Réception non confirmée. Vérifiez le bon dans la liste avant de réessayer.',503)
            ref=clean(res.get('reference'))
            confirmed=ns()['load_ticket'](ticket_id)
            if not confirmed or not (general_reception() or matches_ticket(confirmed)) or clean((confirmed.get('avisArrivee') or confirmed.get('avis_arrivee') or {}).get('client') or confirmed.get('dossier')).casefold()!=info['client'].casefold() or not any(r['ref']==ref for r in active_arrival_documents(confirmed)):
                return error('Réception non confirmée. Vérifiez le ticket auprès du gestionnaire.',503)
            # Le handler historique peut enregistrer le bon malgré une erreur d'actualisation
            # logistique. Vérifier les ESI réellement reçus et signaler sans réessayer.
            warning=False
            try:
                received=next(r for r in (confirmed.get('receptionsAvisArrivee') or []) if clean(r.get('reference'))==ref)
                ids=sorted({clean(esi) for row in received.get('items') or [] for esi in row.get('esi_ids') or [] if clean(esi)})
                if not ids: warning=True
                checked=set()
                for start in range(0,len(ids),80):
                    query='select=esi_id,client,derniere_reception_ref&esi_id=in.('+ns()['_in_filter'](ids[start:start+80])+')&order=esi_id.asc'
                    checked.update(clean(a.get('esi_id')) for a in pages('articles',query) if clean(a.get('client')).casefold()==info['client'].casefold() and clean(a.get('derniere_reception_ref'))==ref)
                warning=warning or checked!=set(ids) or bool(res.get('article_update_warning'))
            except Exception:
                warning=True
                current_app.logger.exception('Contrôle logistique post-réception PYMO')
            return jsonify(ok=True,reference=ref,redirect=url_for('agent_pymo.arrival_receive',ticket_id=ticket_id,espace='esi' if general_reception() else None,success=ref,verification='1' if warning else None))
    except ValueError as exc: return error(str(exc))
    except RuntimeError:
        current_app.logger.exception('Validation réception PYMO')
        return error('Réception non confirmée. Actualisez avant de réessayer.',503)

from reception_avis_common import register_arrival_creation
register_arrival_creation(bp)

def register_agent_pymo(app, namespace):
    app.extensions['agent_pymo_ns']=namespace
    from trello_pymo import due_label
    app.add_template_filter(due_label,'trello_due')
    app.register_blueprint(bp)
