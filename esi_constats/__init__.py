from .annotations import validate_annotations, active_annotations, render_annotations
from flask import Blueprint, current_app, g, session, request, abort, render_template, redirect, url_for, jsonify, send_file
from io import BytesIO
from PIL import Image, ImageOps
from urllib.parse import quote
from urllib.request import Request, urlopen
from urllib.error import HTTPError
import uuid, hashlib, os, json, hmac, secrets
from datetime import datetime, timezone

bp = Blueprint('constats', __name__)
CATEGORIES = ['État général', 'Anomalies', 'Emballage', 'Avant intervention', 'Après intervention', 'Autre']
PENDING_CATEGORY = 'À classer'
DISCARDED_PREFIX = 'Écartée : '
DISPLAY_CATEGORIES = ['État général', 'Emballage', 'Anomalies', 'Avant intervention', 'Après intervention', 'Autre']

def discarded_category(value):
    return str(value or '').startswith(DISCARDED_PREFIX)
BUCKET = 'esi-constats-prive'
VISIBLE = 'deleted_at=is.null&historical_pending=eq.false'
FORMATS = {'JPEG':'jpg','PNG':'png','WEBP':'webp'}

def db(method, table, query='', payload=None):
    return current_app.extensions['constats_db'](method, table, query, payload)

def q(value): return quote(str(value), safe='')
def uid(): return str(g.esi_user['id'])
def manager(): return g.esi_user['profil'] in ('ADMIN','GESTIONNAIRE')
def agent_pymo(): return (getattr(g,'esi_user',None) or {}).get('profil')=='AGENT_PYMO'
def csrf():
    if not session.get('constats_csrf'): session['constats_csrf'] = secrets.token_urlsafe(32)
    return session['constats_csrf']

def constat_ref(report):
    dossier=str(report.get('dossier') or '').strip() or 'SANS-DOSSIER'
    rid=str(report.get('id') or '').replace('-','').upper()
    return f'CT-{dossier}-{rid[:8]}'

@bp.before_request
def guard():
    if request.endpoint in {'constats.portal','constats.portal_detail','constats.portal_image','constats.portal_export'}:
        if not getattr(g,'esi_user',None) or g.esi_user.get('profil') not in ('ADMIN','GESTIONNAIRE','DEMANDEUR','OPERATEUR','CAISSERIE') or os.getenv('ESI_CONSTATS_PORTAL_TEST','1') != '1' or request.method not in ('GET','HEAD','OPTIONS'): abort(403)
        return
    if not getattr(g,'esi_user',None) or g.esi_user['profil'] not in ('ADMIN','GESTIONNAIRE','DEMANDEUR','OPERATEUR','AGENT_PYMO'): abort(403)
    endpoint=request.endpoint or ''
    if endpoint in ('constats.trash','constats.trash_report','constats.restore_report') and g.esi_user['profil']!='ADMIN': abort(403)
    if endpoint.startswith('constats.historical_') and not manager(): abort(403)
    if endpoint.startswith('constats.historical_') and request.method=='POST':
        maximum=81*1024*1024 if endpoint=='constats.historical_preview' else 5*1024*1024
        if request.content_length is None or request.content_length>maximum: abort(413)
    if request.method == 'POST' and not hmac.compare_digest(str(request.headers.get('X-Constats-CSRF') or request.form.get('csrf') or ''),csrf()): abort(403)

@bp.after_request
def private(response):
    response.headers['Cache-Control'] = 'private, no-store'
    response.headers['X-Content-Type-Options'] = 'nosniff'
    return response

def storage(method, path, data=None, mime=None):
    base=os.environ['SUPABASE_URL'].rstrip('/')+'/storage/v1/object/'
    key=os.environ['SUPABASE_SERVICE_KEY']
    headers={'Authorization':'Bearer '+key,'apikey':key}
    if mime: headers['Content-Type']=mime
    if method=='POST': headers['x-upsert']='false'
    with urlopen(Request(base+BUCKET+'/'+quote(path,safe='/'),data=data,headers=headers,method=method),timeout=60) as r: return r.read()

def get_report(rid):
    rows=db('GET','esi_constats','id=eq.'+q(rid)+'&'+VISIBLE) or []
    if not rows or rows[0].get('deleted_at') or rows[0].get('historical_pending'): abort(404)
    r=rows[0]
    if agent_pymo() and str(r.get('client') or '').strip().casefold()!='pymo': abort(404)
    if not manager() and r['owner_id']!=uid(): abort(403)
    return r

def photos(rid, include_discarded=False):
    result=[]; offset=0
    while True:
        batch=db('GET','esi_constat_photos',f'constat_id=eq.{q(rid)}&order=created_at.asc,id.asc&limit=200&offset={offset}') or []
        result.extend(p for p in batch if include_discarded or not discarded_category(p.get('categorie')))
        offset+=len(batch)
        if len(batch)<200: return result

def jpeg(im, size, quality):
    im=ImageOps.exif_transpose(im).convert('RGB'); im.thumbnail((size,size),Image.Resampling.LANCZOS)
    out=BytesIO(); im.save(out,'JPEG',quality=quality,optimize=True); return out.getvalue()

def dossier_items(dossier, client, enrich=False):
    if not dossier or not client: return []
    if agent_pymo():
        if client.strip().casefold()!='pymo': return []
        from agent_pymo import assert_pymo_dossier
        try: assert_pymo_dossier(dossier)
        except ValueError: return []
        client='PYMO'
    rows=[]
    while True:
        batch=db('GET','articles',f'select={current_app.extensions["constats_article_select"]}&dossier=eq.{q(dossier)}&order=article_no.asc,esi_id.asc&limit=200&offset={len(rows)}') or []
        rows.extend(batch)
        if len(batch)<200: break
    result=[]
    for raw in rows:
        if str(raw.get('client') or '').strip().casefold()!=client.strip().casefold(): continue
        a=current_app.extensions['constats_article_public'](raw)
        if a['categorie_metier'] not in ('ARTICLE','PRE-PACKING'): continue
        fields = ('esi_id','reference','description','projet','charge_projet','dernier_colis','type_colis','colis_esi','longueur_cm','largeur_cm','hauteur_cm','poids_kg','oeuvre_reference','artiste','oeuvre_titre','oeuvre_technique','lieu_stockage','statut_logistique','ref_caisse','parent_esi','partie_label')
        item = {k:a.get(k) for k in fields}
        item.update(kind=a['categorie_metier'],reference=a.get('reference') or '',description=a.get('description') or '',members=current_app.extensions['constats_members'](raw) if a['categorie_metier']=='PRE-PACKING' else [])
        if (raw.get('raw_json') or {}).get('photo_storage_path'):
            item['photo_url'] = url_for('api_article_photo',esi_id=a['esi_id'])
        result.append(item)
    if enrich:
        current_app.extensions['constats_packing_labels'](result)
        by_id = {a['esi_id']:a for a in result if a['kind']=='ARTICLE'}
        for a in result:
            a['member_details'] = [{k:by_id[m].get(k) for k in ('esi_id','reference','description','oeuvre_reference','projet')} for m in a['members'] if m in by_id]
        try:
            histories = article_history([a['esi_id'] for a in result])
            for a in result:
                done = [c for c in histories.get(a['esi_id'],[]) if c['statut']=='Terminé']
                a['constats_count'] = len(done)
                a['constats_last'] = max((c['date'] for c in done),default=None)
        except Exception:
            current_app.logger.exception('Historique constats indisponible')
    return result

@bp.get('/constats/objets')
def objects():
    return jsonify([ {k:v for k,v in a.items() if k!='members'} for a in dossier_items(request.args.get('dossier','').strip(),request.args.get('client','').strip(), enrich=True) ])

def target_fields(fields):
    target=request.form.get('target_esi','').strip()
    if not target:
        if request.form.get('target_mode')!='libre': abort(400, 'Choisissez un Article ou Pre-packing, ou Constat libre.')
        return {'target_esi':None,'target_kind':None,'target_label':None,'member_esi_ids':[]}
    items=dossier_items(fields['dossier'],fields['client'])
    a=next((x for x in items if x['esi_id']==target),None)
    if not a: abort(400,'Objet incompatible avec le dossier ou le client.')
    valid={x['esi_id'] for x in items if x['kind']=='ARTICLE'}
    return dict(target_esi=target,target_kind=a['kind'],target_label=' · '.join(filter(None,[target,a['reference'],a['description']])),member_esi_ids=[m for m in a['members'] if m in valid])

def article_history(ids):
    # Batch lookup, including membership captured at the time of linking.
    result={x:[] for x in ids}
    for start in range(0,len(ids),40):
        chunk=ids[start:start+40]
        quoted=','.join('"'+x.replace('\\','\\\\').replace('"','\\"')+'"' for x in chunk)
        cond='or=(target_esi.in.('+quoted+'),member_esi_ids.ov.{'+quoted+'})'
        client_scope='&client=ilike.PYMO' if agent_pymo() else ''
        offset=0
        while True:
            batch=db('GET','esi_constats','select=id,titre,statut,created_at,finished_at,target_esi,target_kind,member_esi_ids,owner_id&'+q(cond).replace('%3D','=',1)+client_scope+'&'+VISIBLE+f'&order=created_at.desc,id.asc&limit=200&offset={offset}') or []
            for r in batch:
                for key in set([r.get('target_esi')]+(r.get('member_esi_ids') or [])) & set(chunk):
                    result[key].append(dict(id=r['id'],titre=r['titre'],statut=r['statut'],date=r.get('finished_at') or r['created_at'],indirect=key!=r.get('target_esi'),url=url_for('constats.detail',rid=r['id']) if manager() or r['owner_id']==uid() else (url_for('constats.portal_detail',rid=r['id']) if not agent_pymo() and os.getenv('ESI_CONSTATS_PORTAL_TEST','1')=='1' else None)))
            offset+=len(batch)
            if len(batch)<200: break
    return result

def _after_report(rid, client):
    if request.form.get('workspace') == '1':
        return redirect(url_for('constats.home', report=rid,
                                client='PYMO' if request.form.get('scope') == 'PYMO' and str(client or '').strip().casefold()=='pymo' else None))
    return redirect(url_for('constats.detail',rid=rid))


@bp.route('/constats',methods=['GET','POST'])
def home():
    if request.method=='POST':
        fields={k:request.form.get(k,'').strip()[:250] for k in ('dossier','client','titre','lieu')}
        if agent_pymo():
            from agent_pymo import assert_pymo_dossier
            try: assert_pymo_dossier(fields['dossier'])
            except ValueError: abort(403,'Dossier PYMO non identifié.')
            fields['client']='PYMO'
        if not fields['dossier'] or not fields['titre']: abort(400)
        operator=request.form.get('operator','').strip()[:150] if g.esi_user['profil']=='OPERATEUR' else ' '.join(filter(None,[g.esi_user.get('prenom'),g.esi_user.get('nom')]))
        if not operator: abort(400)
        fields.update(target_fields(fields))
        rid=str(uuid.uuid4()); db('POST','esi_constats','',[dict(fields,id=rid,owner_id=uid(),operateur=operator)])
        return _after_report(rid, fields['client'])
    page=max(1,min(100000,request.args.get('page',1,type=int) or 1))
    term=request.args.get('q','').strip()[:100]
    query=VISIBLE+f'&order=created_at.desc,id.asc&limit=101&offset={(page-1)*100}'+('' if manager() else '&owner_id=eq.'+q(uid()))
    if term:
        pattern='*'+term.replace('\\','\\\\').replace('"','\\"')+'*'
        query+='&or='+q('('+','.join(f'{key}.ilike."{pattern}"' for key in ('titre','dossier','client','target_esi','target_label','operateur'))+')')
    # Le raccourci historique de l'espace Agent PYMO doit rester sur ce client,
    # quel que soit le profil ESI autorisé. Les droits propriétaire/gestionnaire restent inchangés.
    if agent_pymo() or request.args.get('client','').strip().casefold()=='pymo': query+='&client=ilike.PYMO'
    # Une seule miniature non écartée par constat, avec les mêmes restrictions de liste.
    try:
        rows=db('GET','esi_constats',query+'&select=*,cover:esi_constat_photos(id)'
                +'&cover.categorie=not.like.'+q(DISCARDED_PREFIX)+'*'
                +'&cover.order=created_at.asc,id.asc&cover.limit=1') or []
    except Exception:
        current_app.logger.warning("Miniatures indisponibles pour la liste de constats")
        rows=db('GET','esi_constats',query) or []
    has_next=len(rows)>100
    rows=[r for r in rows[:100] if not r.get('deleted_at') and not r.get('historical_pending')]
    prefill={k:request.args.get(k,'') for k in ('dossier','client','target_esi','titre')}
    if agent_pymo(): prefill['client']='PYMO'
    scope='PYMO' if agent_pymo() or request.args.get('client','').strip().casefold()=='pymo' else ''
    context=dict(reports=rows,operator=g.esi_user['profil']=='OPERATEUR',prefill=prefill,
                 scope=scope,workspace=True,page=page,has_next=has_next,search_term=term,portal_enabled=os.getenv('ESI_CONSTATS_PORTAL_TEST','1')=='1')
    selected=request.args.get('report')
    report=next((x for x in rows if str(x['id'])==selected),None) if selected else (rows[0] if rows else None)
    if selected and not report:
        try: report=get_report(uuid.UUID(selected))
        except ValueError: abort(404)
        if scope=='PYMO' and str(report.get('client') or '').strip().casefold()!='pymo': abort(404)
    if not report:
        return render_template('constats.html',csrf=csrf(),**context)
    if not manager() and report.get('owner_id') != uid():
        abort(403)
    if agent_pymo() and str(report.get('client') or '').strip().casefold() != 'pymo':
        abort(404)
    return _render_report(report['id'],report,**context)

@bp.get('/constats/<uuid:rid>')
def detail(rid):
    return _render_report(rid,get_report(rid))


def _render_report(rid,r,**context):
    all_photos=[dict(p,display_order=i) for i,p in enumerate(photos(rid,include_discarded=True),1)]
    visible=[p for p in all_photos if not discarded_category(p.get('categorie'))]
    removed=[dict(p,previous_category=p['categorie'][len(DISCARDED_PREFIX):]) for p in all_photos if discarded_category(p.get('categorie'))] if r['statut']=='En cours' else []
    # Historical category names are displayed verbatim, not dropped from the gallery.
    categories=DISPLAY_CATEGORIES+[c for c in dict.fromkeys(p['categorie'] for p in visible) if c not in CATEGORIES and c!=PENDING_CATEGORY]
    return render_template('constat_detail.html',r=r,photos=visible,discarded=removed,categories=categories,
                           pending_category=PENDING_CATEGORY,discarded_prefix=DISCARDED_PREFIX,csrf=csrf(),**context)

@bp.post('/constats/<uuid:rid>/photo')
def upload(rid):
    r=get_report(rid)
    if r['statut']!='En cours': abort(409)
    category=request.form.get('category', PENDING_CATEGORY)
    if category not in (*CATEGORIES, PENDING_CATEGORY): abort(400)
    f=request.files.get('photo')
    if not f: abort(400)
    raw=f.stream.read(25*1024*1024+1)
    if len(raw)>25*1024*1024: return jsonify(error='Photo trop volumineuse (25 Mio maximum).'),413
    try:
        im=Image.open(BytesIO(raw)); fmt=im.format
        if fmt not in FORMATS or im.width*im.height>60_000_000: raise ValueError()
        im.load(); thumb=jpeg(im,400,72); pdf=jpeg(im,1000,60)
    except Exception: return jsonify(error='Image non prise en charge : JPEG, PNG ou WebP.'),400
    # The browser can retry the same photo after a lost response. Never
    # overwrite an original, and accept a retry only for the identical bytes.
    supplied_id=request.form.get('photo_id')
    try:
        pid=str(uuid.UUID(supplied_id)) if supplied_id else str(uuid.uuid4())
    except (ValueError,TypeError,AttributeError):
        return jsonify(error='Identifiant photo invalide.'),400
    sha=hashlib.sha256(raw).hexdigest()
    def existing_upload():
        rows=db('GET','esi_constat_photos',f'id=eq.{q(pid)}&constat_id=eq.{q(rid)}') or []
        if rows:
            p=rows[0]
            if p['sha256']!=sha: abort(409,'Identifiant photo déjà utilisé.')
            return jsonify(ok=True,id=pid,category=p['categorie'])
        return None
    if supplied_id:
        previous=existing_upload()
        if previous is not None: return previous
    prefix=f'{rid}/{pid}'; original=prefix+'.'+FORMATS[fmt]
    def store_part(path,data,mime):
        try:
            storage('POST',path,data,mime)
        except HTTPError:
            # A previous interrupted upload may have already stored this part.
            if not supplied_id or storage('GET',path)!=data: raise
    store_part(original,raw,Image.MIME[fmt])
    store_part(prefix+'-thumb.jpg',thumb,'image/jpeg')
    store_part(prefix+'-pdf.jpg',pdf,'image/jpeg')
    if get_report(rid)['statut']!='En cours': abort(409)
    try:
        db('POST','esi_constat_photos','',[{'id':pid,'constat_id':str(rid),'categorie':category,'original_path':original,'mime':Image.MIME[fmt],'octets':len(raw),'sha256':sha}])
    except Exception:
        if supplied_id:
            previous=existing_upload()
            if previous is not None: return previous
        raise
    return jsonify(ok=True,id=pid,category=category)

def _photo_selection(rid,data,include_discarded=False):
    if not isinstance(data,dict):
        return None,(jsonify(error='Données invalides.'),400)
    raw_ids=data.get('ids')
    if not isinstance(raw_ids,list) or not 1<=len(raw_ids)<=200:
        return None,(jsonify(error='Sélectionnez une à 200 photos.'),400)
    try:
        ids=list(dict.fromkeys(str(uuid.UUID(value)) for value in raw_ids))
    except (ValueError,TypeError,AttributeError):
        return None,(jsonify(error='Sélection de photos invalide.'),400)
    existing={p['id']:p for p in photos(rid,include_discarded=include_discarded)}
    if any(pid not in existing for pid in ids):
        return None,(jsonify(error='Une photo ne fait pas partie de ce constat.'),404)
    return [existing[pid] for pid in ids],None

def _apply_photo_categories(rid,changes):
    # Optimistic category and annotation revision checks prevent a second
    # operator from silently overwriting a classification or an annotation.
    groups={}
    for p,destination in changes:
        if p['categorie']==destination: continue
        revision=p.get('annotation_revision')
        key=(p['categorie'],destination,'annotation_revision' in p,revision)
        groups.setdefault(key,[]).append(p['id'])
    for (source,destination,has_revision,revision),ids in groups.items():
        cond=f'constat_id=eq.{q(rid)}&id=in.({",".join(ids)})&categorie=eq.{q(source)}'
        if has_revision:
            cond+='&annotation_revision=is.null' if revision is None else '&annotation_revision=eq.'+q(revision)
        db('PATCH','esi_constat_photos',cond,{'categorie':destination})
    expected={p['id']:destination for p,destination in changes}
    result={p['id']:p['categorie'] for p in photos(rid,include_discarded=True) if p['id'] in expected}
    return jsonify(ok=all(result.get(pid)==v for pid,v in expected.items()),categories=result)

@bp.post('/constats/<uuid:rid>/photos/classify')
def classify_photos(rid):
    if get_report(rid)['statut']!='En cours': abort(409)
    data=request.get_json(silent=True)
    selected,error=_photo_selection(rid,data)
    if error is not None: return error
    category=data.get('category')
    expected=data.get('expected')
    if category not in CATEGORIES and not (category==PENDING_CATEGORY and isinstance(expected,dict)):
        return jsonify(error='Choisissez une catégorie valide.'),400
    if expected is not None and not isinstance(expected,dict):
        return jsonify(error='Sélection invalide.'),400
    for p in selected:
        # Legacy clients can classify pending photos only. The new UI sends
        # the previous category when correcting a selection.
        source=p['categorie']
        if source==category: continue
        if expected is None:
            if source!=PENDING_CATEGORY:
                return jsonify(error='Une photo a déjà été classée ailleurs. Actualisez le constat.'),409
        elif expected.get(p['id'])!=source:
            return jsonify(error='Une photo a été modifiée ailleurs. Actualisez le constat.'),409
        if source=='Anomalies' and category!='Anomalies' and active_annotations(p):
            return jsonify(error='Une photo sélectionnée possède des annotations. Effacez-les explicitement avant de modifier son type.'),409
    return _apply_photo_categories(rid,[(p,category) for p in selected])

@bp.post('/constats/<uuid:rid>/photos/discard')
def discard_photos(rid):
    if get_report(rid)['statut']!='En cours': abort(409)
    data=request.get_json(silent=True)
    selected,error=_photo_selection(rid,data,include_discarded=True)
    if error is not None: return error
    expected=data.get('expected')
    if not isinstance(expected,dict): return jsonify(error='Sélection invalide.'),400
    changes=[]
    for p in selected:
        source=p['categorie']
        # Idempotent retry: already discarded using the expected category.
        desired=DISCARDED_PREFIX+str(expected.get(p['id'],''))
        if source==desired and discarded_category(source):
            changes.append((p,source));continue
        if discarded_category(source) or source!=expected.get(p['id']):
            return jsonify(error='Une photo a été modifiée ailleurs. Actualisez le constat.'),409
        changes.append((p,DISCARDED_PREFIX+source))
    return _apply_photo_categories(rid,changes)

@bp.post('/constats/<uuid:rid>/photos/restore')
def restore_photos(rid):
    if get_report(rid)['statut']!='En cours': abort(409)
    data=request.get_json(silent=True)
    selected,error=_photo_selection(rid,data,include_discarded=True)
    if error is not None: return error
    expected=data.get('expected')
    if not isinstance(expected,dict): return jsonify(error='Sélection invalide.'),400
    changes=[]
    for p in selected:
        source=p['categorie']; previous=expected.get(p['id'])
        if not isinstance(previous,str) or not discarded_category(previous):
            return jsonify(error='Sélection invalide.'),400
        destination=previous[len(DISCARDED_PREFIX):]
        if source==destination: changes.append((p,source));continue
        if source!=previous:
            return jsonify(error='Une photo a été modifiée ailleurs. Actualisez le constat.'),409
        changes.append((p,destination))
    return _apply_photo_categories(rid,changes)

def get_photo(rid,pid):
    rows=db('GET','esi_constat_photos',f'id=eq.{q(pid)}&constat_id=eq.{q(rid)}') or []
    if not rows: abort(404)
    return rows[0]

def photo_jpeg(rid,p,kind):
    shapes=active_annotations(p)
    if kind=='annotated':
        if not shapes: abort(404)
        return render_annotations(storage('GET',p['original_path']),shapes,2000,85)
    if kind=='thumb':
        raw=storage('GET',f"{rid}/{p['id']}-thumb.jpg")
        return render_annotations(raw,shapes,400,80)
    if kind=='pdf':
        raw=storage('GET',f"{rid}/{p['id']}-pdf.jpg")
        return render_annotations(raw,shapes,1000,80)
    # An unannotated, screen-friendly source for the editor.
    if kind=='editor':
        if p['categorie']!='Anomalies': abort(403)
        with Image.open(BytesIO(storage('GET',p['original_path']))) as im:
            return jpeg(im,2000,88)
    abort(404)

def photo_response(rid,p,kind):
    if kind=='original':
        return send_file(BytesIO(storage('GET',p['original_path'])),mimetype=p['mime'])
    return send_file(BytesIO(photo_jpeg(rid,p,kind)),mimetype='image/jpeg')

@bp.get('/constats/<uuid:rid>/photo/<uuid:pid>/<kind>')
def image(rid,pid,kind):
    get_report(rid)
    if kind not in ('original','thumb','annotated','editor'): abort(404)
    return photo_response(rid,get_photo(rid,pid),kind)

@bp.route('/constats/<uuid:rid>/photo/<uuid:pid>/annotations',methods=['GET','POST'])
def annotations(rid,pid):
    r=get_report(rid)
    p=get_photo(rid,pid)
    if p['categorie']!='Anomalies': abort(403)
    if 'annotations' not in p or 'annotation_revision' not in p:
        return jsonify(error="Migration constats_annotations.sql nécessaire."),503
    if request.method=='GET':
        return jsonify(annotations=active_annotations(p),revision=p.get('annotation_revision'))
    # Existing owner / manager rights; validated reports remain editable only
    # for annotation overlays, not for the underlying photos or observations.
    if request.content_length is not None and request.content_length>2*1024*1024:
        return jsonify(error='Annotations trop volumineuses.'),413
    data=request.get_json(silent=True)
    if not isinstance(data,dict):
        return jsonify(error='Données invalides.'),400
    try:
        shapes=validate_annotations(data.get('annotations'))
    except (ValueError,TypeError,OverflowError) as e:
        return jsonify(error=str(e)),400
    revision=data.get('revision')
    if 'revision' not in data or (revision is not None and not isinstance(revision,str)):
        return jsonify(error='Version invalide.'),400
    if revision!=p.get('annotation_revision'):
        return jsonify(error='Cette photo a été modifiée ailleurs. Rouvrez l’éditeur pour récupérer la dernière version.'),409
    # Optimistic concurrency, including the first save.
    cond='annotation_revision=is.null' if revision is None else 'annotation_revision=eq.'+q(revision)
    new_revision=str(uuid.uuid4())
    rows=db('PATCH','esi_constat_photos',f'id=eq.{q(pid)}&constat_id=eq.{q(rid)}&categorie=eq.Anomalies&'+cond,
            dict(annotations=shapes,annotation_revision=new_revision,
                 annotation_updated_at=datetime.now(timezone.utc).isoformat(),annotation_updated_by=uid()))
    if not rows:
        return jsonify(error='Cette photo a été modifiée ailleurs. Rouvrez l’éditeur.'),409
    return jsonify(ok=True,annotated=bool(shapes),revision=new_revision)

@bp.post('/constats/<uuid:rid>/finish')
def finish(rid):
    r=get_report(rid)
    if r['statut']!='En cours': abort(409)
    ps=photos(rid)
    if not ps: abort(400)
    if any(p['categorie']==PENDING_CATEGORY for p in ps):
        abort(409, 'Classez toutes les photos avant de valider le constat.')
    db('PATCH','esi_constats',f'id=eq.{q(rid)}&statut=eq.En%20cours',{'statut':'Terminé','observations':request.form.get('observations','')[:5000],'finished_at':datetime.now(timezone.utc).isoformat()})
    return _after_report(rid, r.get('client'))

@bp.get('/constats/<uuid:rid>/pdf')
def export(rid):
    from pathlib import Path
    from .pdf import build_pdf
    r=get_report(rid); ps=photos(rid); cat=request.args.get('categorie','')
    if cat: ps=[p for p in ps if p['categorie']==cat]
    out=build_pdf(r,ps,lambda p:photo_jpeg(rid,p,'pdf'),Path(current_app.static_folder)/'logo.png',request.url_root.rstrip('/')+url_for('constats.detail',rid=rid),cat)
    return send_file(out,mimetype='application/pdf',as_attachment=True,download_name=f'{constat_ref(r)}.pdf')


# Read-only internal test portal. Never use these routes for external accounts.
def portal_report(rid):
    rows=db('GET','esi_constats','id=eq.'+q(rid)+'&'+VISIBLE) or []
    if not rows or rows[0]['statut'] != 'Terminé' or rows[0].get('deleted_at') or rows[0].get('historical_pending'): abort(404)
    return rows[0]

def portal_rows():
    rows=[]
    while True:
        batch=db('GET','esi_constats',f'{VISIBLE}&statut=eq.{q("Terminé")}&order=finished_at.desc.nullslast,created_at.desc,id.asc&limit=200&offset={len(rows)}') or []
        rows.extend(batch)
        if len(batch)<200: break
    by_id={r['id']:r for r in rows}
    for r in rows:
        r.update(photo_count=0, anomalies=0, ref=constat_ref(r))
    if not rows: return rows
    offset=0
    while True:
        batch=db('GET','esi_constat_photos',f'select=constat_id,id,categorie&order=created_at.asc,id.asc&limit=500&offset={offset}') or []
        for p in batch:
            item=by_id.get(p['constat_id'])
            if item and not discarded_category(p.get('categorie')):
                item.setdefault('cover',p['id'])
                item['photo_count']+=1
                if p['categorie']=='Anomalies': item['anomalies']+=1
        offset+=len(batch)
        if len(batch)<500: break
    return rows

def render_portal(rid=None):
    if rid and request.args.get('panel')=='1':
        r=portal_report(rid)
        ps=photos(rid)
        categories=DISPLAY_CATEGORIES+[c for c in dict.fromkeys(p['categorie'] for p in ps) if c not in CATEGORIES]
        return render_template('constats_portal_detail.html',r=r,photos=ps,categories=categories,
                               ref=constat_ref(r),active_annotations=active_annotations)
    if rid: portal_report(rid)
    return render_template('constats_portal.html',reports=portal_rows(),selected=str(rid or ''))

@bp.get('/constats/espace-client')
def portal():
    return render_portal()

@bp.get('/constats/espace-client/<uuid:rid>')
def portal_detail(rid):
    return render_portal(rid)

@bp.get('/constats/espace-client/<uuid:rid>/photo/<uuid:pid>/<kind>')
def portal_image(rid,pid,kind):
    portal_report(rid)
    if kind not in ('original','thumb','annotated'): abort(404)
    p=get_photo(rid,pid)
    if discarded_category(p.get('categorie')): abort(404)
    return photo_response(rid,p,kind)

@bp.get('/constats/espace-client/<uuid:rid>/pdf')
def portal_export(rid):
    from pathlib import Path
    from .pdf import build_pdf
    r=portal_report(rid); ps=photos(rid); cat=''
    if not ps and not r.get('historical_sha256'): abort(400)
    out=build_pdf(r,ps,lambda p:photo_jpeg(rid,p,'pdf'),Path(current_app.static_folder)/'logo.png',url_for('constats.portal_detail',rid=rid,_external=True),cat)
    return send_file(out,mimetype='application/pdf',as_attachment=True,download_name=f'{constat_ref(r)}.pdf')


# Register historical import and administrator trash routes on the same blueprint.
from . import historical_routes  # noqa: E402,F401
