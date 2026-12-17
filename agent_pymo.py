"""Espace Agent PYMO : routes indépendantes, données filtrées et actions limitées."""
from datetime import datetime, timezone
from zoneinfo import ZoneInfo
from urllib.parse import quote
import json, hmac, secrets, uuid, re
from flask import Blueprint, abort, current_app, g, jsonify, render_template, redirect, request, session, url_for
from pymo_scope import clean, is_pymo, norm, first, obj, matches_ticket, ticket_summary, agenda_key, valid_date

bp = Blueprint('agent_pymo', __name__, url_prefix='/agent-pymo')
ROLES = ('AGENT_PYMO','ADMIN')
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
            raise ValueError('Un élément sélectionné est hors périmètre PYMO.')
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
        summaries=[s for t in all_movement_tickets() if (s:=ticket_summary(t,today()))]
        arrivals=sorted((s for s in summaries if s['kind']=='arrival' and not s['complete']),key=agenda_key)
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
    return page(view='home',arrivals=arrivals,pickups=pickups,recent=recent,tasks=tasks,planning_error=planning_error,tasks_error=tasks_error)

@bp.get('/avis/<ticket_id>')
def detail(ticket_id):
    t=ns()['load_ticket'](ticket_id)
    if not t or not matches_ticket(t): abort(404)
    s=ticket_summary(t,today())
    if not s: abort(404)
    return page(view='detail',event=s)

@bp.get('/avis/<ticket_id>/pdf')
def arrival_pdf(ticket_id):
    t=ns()['load_ticket'](ticket_id)
    if not t or not matches_ticket(t) or ticket_summary(t,today()) is None or ticket_summary(t,today())['kind']!='arrival':
        abort(404)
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
    reports=list(pages('esi_constats','select=id,client,dossier,statut,owner_id,created_at,target_esi,member_esi_ids,reception_ticket_id,reception_ref&client=ilike.PYMO&order=id.asc')) if ids else []
    return receipt_queue(receipts,articles,reports,clean(user()['id']),user()['profil']=='ADMIN')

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

def register_agent_pymo(app, namespace):
    app.extensions['agent_pymo_ns']=namespace
    app.register_blueprint(bp)
