"""Imports historiques et corbeille. Les routes restent dans le blueprint existant."""
import base64
import hashlib
import re
import uuid
from datetime import date, datetime, timedelta, timezone
from io import BytesIO
from urllib.error import HTTPError

from flask import abort, current_app, g, jsonify, redirect, render_template, request, url_for
from itsdangerous import BadSignature, URLSafeTimedSerializer
from PIL import Image

from . import bp, CATEGORIES, csrf, db, dossier_items, jpeg, manager, photos, q, storage, uid
from .historical import MAX_PDF, extract_pdf, norm

def admin():
    return g.esi_user.get('profil') == 'ADMIN'

def require_admin():
    if not admin(): abort(403)

def require_manager():
    if not manager(): abort(403)

def now():
    return datetime.now(timezone.utc).isoformat()

def pending_row(rid):
    rows=db('GET','esi_constats',f'id=eq.{q(rid)}&historical_pending=eq.true&deleted_at=is.null') or []
    if not rows or rows[0].get('deleted_at') or not rows[0].get('historical_pending'): abort(404)
    return rows[0]

def find_source(sha):
    rows=db('GET','esi_constats','historical_sha256=eq.'+q(sha)+'&limit=1') or []
    return rows[0] if rows else None

def manifest_identity(manifest):
    return [(p['sha256'],p['page']) for p in (manifest or [])]

def signer():
    return URLSafeTimedSerializer(current_app.secret_key,salt='esi-constats-historique-v1')

def candidates(meta):
    """Propose exact matches only; selection is always explicit."""
    values=[]
    for key in ('esi','inventaire','reference'):
        value=meta.get(key,'').strip()
        if re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9 -]{1,60}',value):
            values.append((key,value))
    if not values: return []
    found={}
    for key,value in values:
        # Only safe alphanumeric identifiers become filters, and client is checked
        # on the server again. search_text contains the inventory in raw_json.
        cond=('esi_id=eq.' if key=='esi' else 'reference=ilike.')+q(value)
        if key=='inventaire': cond='search_text=ilike.'+q('*'+value+'*')
        rows=db('GET','articles','select='+current_app.extensions['constats_article_select']+'&'+cond+'&order=esi_id.asc&limit=100') or []
        for raw in rows:
            a=current_app.extensions['constats_article_public'](raw)
            if a.get('categorie_metier') not in ('ARTICLE','PRE-PACKING'): continue
            if meta.get('client') and norm(a.get('client'))!=norm(meta['client']): continue
            if meta.get('dossier') and norm(a.get('dossier'))!=norm(meta['dossier']): continue
            if key=='inventaire' and norm(value) not in {norm(a.get(k)) for k in ('reference','oeuvre_reference','oeuvre_inventaire','esi_id')}: continue
            if not a.get('dossier') or not a.get('client') or not a.get('esi_id'): continue
            found[a['esi_id']]={k:a.get(k) or '' for k in ('esi_id','reference','description','dossier','client','categorie_metier')}
    return list(found.values())[:50]

@bp.get('/constats/import-historique')
def historical_import():
    require_manager()
    pending=db('GET','esi_constats','select=id,titre,client,dossier,target_esi,historical_imported_at&historical_pending=eq.true&deleted_at=is.null&order=historical_imported_at.desc&limit=100') or []
    return render_template('constats_historical.html',csrf=csrf(),pending=pending,scope='PYMO' if request.args.get('client')=='PYMO' else '')

@bp.post('/constats/import-historique/analyser')
def historical_preview():
    require_manager()
    f=request.files.get('pdf')
    if not f: return jsonify(error='Sélectionnez un PDF.'),400
    raw=f.stream.read(MAX_PDF+1)
    if len(raw)>MAX_PDF: return jsonify(error='PDF trop volumineux (80 Mio).'),413
    sha=hashlib.sha256(raw).hexdigest()
    old=find_source(sha)
    if old and (old.get('deleted_at') or not old.get('historical_pending')):
        return jsonify(duplicate=True,trashed=bool(old.get('deleted_at')),id=old['id'])
    try: result=extract_pdf(raw,f.filename or 'constat.pdf')
    except ValueError as exc: return jsonify(error=str(exc)),400
    except Exception:
        current_app.logger.exception('Extraction PDF historique impossible')
        return jsonify(error='PDF non pris en charge ou extraction incomplète.'),422
    del raw
    images=result.pop('images')
    manifest=[{k:p[k] for k in ('sha256','categorie','page')} for p in images]
    if old and manifest_identity(old.get('historical_manifest'))!=manifest_identity(manifest):
        return jsonify(error='Le résultat de l’extraction a changé depuis le premier import. Demandez une vérification à un administrateur.'),409
    token=signer().dumps(dict(sha256=sha,manifest=manifest))
    existing=None
    if old:
        existing={k:old.get(k) for k in ('id','client','dossier','target_esi','titre','lieu','operateur','observations')}
        existing['date']=str(old.get('finished_at') or old['created_at'])[:10]
        existing['uploaded']=[p['id'] for p in photos(old['id'],include_discarded=True)]
        for p,m in zip(images,old.get('historical_manifest') or []): p['categorie']=m['categorie']
    proposed=[]
    if not old:
        try: proposed=candidates(result['metadata'])
        except Exception:
            current_app.logger.exception('Correspondances historiques indisponibles')
    return jsonify(**result,token=token,existing=existing,candidates=proposed,
                   images=[dict(p,data=base64.b64encode(p['data']).decode('ascii')) for p in images])

def resume_response(old,manifest):
    ids={p['id'] for p in photos(old['id'],include_discarded=True)}
    return jsonify(id=old['id'],uploaded=[i for i in range(len(manifest)) if photo_id(old['id'],i) in ids])

@bp.post('/constats/import-historique/initialiser')
def historical_start():
    require_manager()
    data=request.get_json(silent=True)
    if not isinstance(data,dict): return jsonify(error='Données invalides.'),400
    try:
        ticket=signer().loads(data.get('token',''),max_age=3600*12)
        sha=ticket['sha256']; manifest=ticket['manifest']
    except (BadSignature,KeyError,TypeError,ValueError):
        return jsonify(error='Analyse expirée ou invalide. Réanalysez le PDF.'),400
    old=find_source(sha)
    if old:
        if old.get('deleted_at') or not old.get('historical_pending'):
            return jsonify(error='Ce PDF est déjà importé (ou dans la corbeille).'),409
        if manifest_identity(old.get('historical_manifest'))!=manifest_identity(manifest): return jsonify(error='Extraction différente du lot en cours.'),409
        return resume_response(old,manifest)
    cats=data.get('categories')
    if not isinstance(cats,list) or len(cats)!=len(manifest) or any(c not in CATEGORIES for c in cats):
        return jsonify(error='Classement des photos invalide.'),400
    manifest=[dict(p,categorie=c) for p,c in zip(manifest,cats)]
    fields={k:str(data.get(k) or '').strip()[:250] for k in ('dossier','client','titre','lieu')}
    target=str(data.get('target_esi') or '').strip()
    if not all(fields[k] for k in ('dossier','client','titre')) or not target:
        return jsonify(error='Client, dossier, titre et rattachement sont obligatoires.'),400
    try:
        d=date.fromisoformat(str(data.get('date','')))
        if d>date.today() or d.year<1900: raise ValueError()
    except (ValueError,TypeError): return jsonify(error='Renseignez la date réelle du constat.'),400
    items=dossier_items(fields['dossier'],fields['client'])
    a=next((x for x in items if x['esi_id']==target),None)
    if not a: return jsonify(error='Article ou Pre-packing incompatible avec ce client/dossier.'),400
    valid={x['esi_id'] for x in items if x['kind']=='ARTICLE'}
    fields.update(target_esi=target,target_kind=a['kind'],target_label=' · '.join(filter(None,[target,a['reference'],a['description']])),
                  member_esi_ids=[m for m in a['members'] if m in valid])
    stamp=d.isoformat()+'T00:00:00+00:00'
    # Existing reports predating this importer lack a source SHA. Flag a same
    # target/date as a possible duplicate, even if its title differs.
    if not data.get('confirm_duplicate'):
        end=(d+timedelta(days=1)).isoformat()+'T00:00:00+00:00'
        dates=f'(and(finished_at.gte.{stamp},finished_at.lt.{end}),and(finished_at.is.null,created_at.gte.{stamp},created_at.lt.{end}))'
        similar=db('GET','esi_constats','select=id,titre,target_esi,client,dossier,created_at,finished_at,deleted_at,historical_pending'
                   +'&target_esi=eq.'+q(target)+'&client=eq.'+q(fields['client'])+'&dossier=eq.'+q(fields['dossier'])
                   +'&historical_pending=eq.false&or='+q(dates)+'&limit=30') or []
        similar=[r for r in similar if r.get('target_esi')==target and str(r.get('finished_at') or r.get('created_at') or '')[:10]==d.isoformat()
                 and norm(r.get('client'))==norm(fields['client']) and r.get('dossier')==fields['dossier'] and not r.get('historical_pending')]
        if similar:
            return jsonify(error='Un constat existe déjà pour cet élément à cette date. Vérifiez le doublon avant de continuer.',
                           possible_duplicate=True,matches=[dict(titre=r.get('titre'),trashed=bool(r.get('deleted_at'))) for r in similar]),409
    rid=str(uuid.uuid4())
    record=dict(fields,id=rid,owner_id=uid(),operateur=str(data.get('operateur') or '').strip()[:150] or 'Non renseigné (historique)',
                observations=str(data.get('observations') or '')[:5000],created_at=stamp,finished_at=stamp,statut='En cours',
                historical_sha256=sha,historical_manifest=manifest,historical_pending=True,historical_imported_at=now())
    try: db('POST','esi_constats','',[record])
    except Exception:
        # Unique SHA prevents a race between two imports.
        old=find_source(sha)
        if old and old.get('historical_pending') and not old.get('deleted_at') and manifest_identity(old.get('historical_manifest'))==manifest_identity(manifest):
            return resume_response(old,manifest)
        raise
    return jsonify(id=rid,uploaded=[])

def photo_id(rid,index):
    return str(uuid.uuid5(uuid.UUID(str(rid)),f'historical-photo-{index}'))

@bp.post('/constats/import-historique/<uuid:rid>/photo/<int:index>')
def historical_upload(rid,index):
    require_manager()
    row=pending_row(rid)
    manifest=row.get('historical_manifest') or []
    if not 0<=index<len(manifest): abort(404)
    photo=manifest[index]
    f=request.files.get('photo')
    raw=f.stream.read(4*1024*1024+1) if f else b''
    if len(raw)>4*1024*1024 or hashlib.sha256(raw).hexdigest()!=photo['sha256']:
        return jsonify(error='Photo différente du résultat de l’analyse.'),400
    pid=photo_id(rid,index)
    existing=db('GET','esi_constat_photos',f'id=eq.{q(pid)}&constat_id=eq.{q(rid)}') or []
    if existing:
        if existing[0]['sha256']!=photo['sha256']: abort(409)
        return jsonify(ok=True)
    with Image.open(BytesIO(raw)) as im:
        if im.format!='JPEG' or im.width*im.height>4_000_000: abort(400)
        thumb=jpeg(im,400,72); pdf=jpeg(im,1000,60)
    prefix=f'{rid}/{pid}'
    for path,blob in ((prefix+'.jpg',raw),(prefix+'-thumb.jpg',thumb),(prefix+'-pdf.jpg',pdf)):
        try: storage('POST',path,blob,'image/jpeg')
        except HTTPError:
            if storage('GET',path)!=blob: raise
    # Stable chronological ordering even after resumed or concurrent uploads.
    stamp=str(row['created_at'])[:10]+f'T00:{index//60:02d}:{index%60:02d}+00:00'
    record=dict(id=pid,constat_id=str(rid),categorie=photo['categorie'],original_path=prefix+'.jpg',
                mime='image/jpeg',octets=len(raw),sha256=photo['sha256'],created_at=stamp)
    try: db('POST','esi_constat_photos','',[record])
    except Exception:
        old=db('GET','esi_constat_photos',f'id=eq.{q(pid)}&constat_id=eq.{q(rid)}') or []
        if not old or old[0]['sha256']!=photo['sha256']: raise
    return jsonify(ok=True)

@bp.post('/constats/import-historique/<uuid:rid>/terminer')
def historical_finish(rid):
    require_manager()
    rows=db('GET','esi_constats',f'id=eq.{q(rid)}&deleted_at=is.null') or []
    if not rows or not rows[0].get('historical_sha256'): abort(404)
    row=rows[0]
    if not row.get('historical_pending'):
        return jsonify(ok=True,url=url_for('constats.detail',rid=rid))
    expected={photo_id(rid,i):p['sha256'] for i,p in enumerate(row.get('historical_manifest') or [])}
    actual={p['id']:p['sha256'] for p in photos(rid,include_discarded=True)}
    if expected!=actual: return jsonify(error='Import incomplet. Reprenez les photographies manquantes.'),409
    changed=db('PATCH','esi_constats',f'id=eq.{q(rid)}&historical_pending=eq.true&deleted_at=is.null',
       {'statut':'Terminé','historical_pending':False})
    if not changed:
        updated=db('GET','esi_constats',f'id=eq.{q(rid)}&historical_pending=eq.false&deleted_at=is.null&statut=eq.Terminé') or []
        if not updated: return jsonify(error='Publication non confirmée. Réessayez.'),409
    return jsonify(ok=True,url=url_for('constats.detail',rid=rid))

@bp.get('/constats/corbeille')
def trash():
    require_admin()
    page=max(1,min(100000,request.args.get('page',1,type=int) or 1))
    rows=db('GET','esi_constats',f'deleted_at=not.is.null&order=deleted_at.desc,id.asc&limit=101&offset={(page-1)*100}') or []
    return render_template('constats_trash.html',reports=rows[:100],page=page,has_next=len(rows)>100,csrf=csrf())

@bp.post('/constats/<uuid:rid>/supprimer')
def trash_report(rid):
    require_admin()
    rows=db('PATCH','esi_constats',f'id=eq.{q(rid)}&deleted_at=is.null',
            {'deleted_at':now(),'deleted_by':uid()})
    if not rows: abort(404)
    return redirect(url_for('constats.home',client='PYMO' if request.form.get('scope')=='PYMO' else None))

@bp.post('/constats/<uuid:rid>/restaurer')
def restore_report(rid):
    require_admin()
    try:
        rows=db('PATCH','esi_constats',f'id=eq.{q(rid)}&deleted_at=not.is.null',
                {'deleted_at':None,'deleted_by':None})
    except RuntimeError as exc:
        if '23505' in str(exc):
            abort(409,'Un autre constat est déjà rattaché à cette réception. Résolvez le conflit avant la restauration.')
        raise
    if not rows: abort(404)
    return redirect(url_for('constats.trash'))
