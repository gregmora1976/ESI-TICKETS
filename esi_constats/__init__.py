from flask import Blueprint, current_app, g, session, request, abort, render_template, redirect, url_for, jsonify, send_file
from io import BytesIO
from PIL import Image, ImageOps
from urllib.parse import quote
from urllib.request import Request, urlopen
import uuid, hashlib, os, json, hmac, secrets
from datetime import datetime, timezone

bp = Blueprint('constats', __name__)
CATEGORIES = ['État général', 'Anomalies', 'Emballage', 'Avant intervention', 'Après intervention', 'Autre']
BUCKET = 'esi-constats-prive'
FORMATS = {'JPEG':'jpg','PNG':'png','WEBP':'webp'}

def db(method, table, query='', payload=None):
    return current_app.extensions['constats_db'](method, table, query, payload)

def q(value): return quote(str(value), safe='')
def uid(): return str(g.esi_user['id'])
def manager(): return g.esi_user['profil'] in ('ADMIN','GESTIONNAIRE')
def csrf():
    if not session.get('constats_csrf'): session['constats_csrf'] = secrets.token_urlsafe(32)
    return session['constats_csrf']

@bp.before_request
def guard():
    if not getattr(g,'esi_user',None) or g.esi_user['profil'] not in ('ADMIN','GESTIONNAIRE','DEMANDEUR','OPERATEUR'): abort(403)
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
    rows=db('GET','esi_constats','id=eq.'+q(rid)) or []
    if not rows: abort(404)
    r=rows[0]
    if not manager() and r['owner_id']!=uid(): abort(403)
    return r

def photos(rid):
    result=[]
    while True:
        batch=db('GET','esi_constat_photos',f'constat_id=eq.{q(rid)}&order=created_at.asc,id.asc&limit=200&offset={len(result)}') or []
        result.extend(batch)
        if len(batch)<200: return result

def jpeg(im, size, quality):
    im=ImageOps.exif_transpose(im).convert('RGB'); im.thumbnail((size,size),Image.Resampling.LANCZOS)
    out=BytesIO(); im.save(out,'JPEG',quality=quality,optimize=True); return out.getvalue()

@bp.route('/constats',methods=['GET','POST'])
def home():
    if request.method=='POST':
        fields={k:request.form.get(k,'').strip()[:250] for k in ('dossier','client','titre','lieu')}
        if not fields['dossier'] or not fields['titre']: abort(400)
        operator=request.form.get('operator','').strip()[:150] if g.esi_user['profil']=='OPERATEUR' else ' '.join(filter(None,[g.esi_user.get('prenom'),g.esi_user.get('nom')]))
        if not operator: abort(400)
        rid=str(uuid.uuid4()); db('POST','esi_constats','',[dict(fields,id=rid,owner_id=uid(),operateur=operator)])
        return redirect(url_for('constats.detail',rid=rid))
    query='order=created_at.desc&limit=200'+('' if manager() else '&owner_id=eq.'+q(uid()))
    rows=db('GET','esi_constats',query) or []
    return render_template('constats.html',reports=rows,csrf=csrf(),operator=g.esi_user['profil']=='OPERATEUR')

@bp.get('/constats/<uuid:rid>')
def detail(rid):
    r=get_report(rid)
    return render_template('constat_detail.html',r=r,photos=photos(rid),categories=CATEGORIES,csrf=csrf())

@bp.post('/constats/<uuid:rid>/photo')
def upload(rid):
    r=get_report(rid)
    if r['statut']!='En cours': abort(409)
    category=request.form.get('category')
    if category not in CATEGORIES: abort(400)
    f=request.files.get('photo')
    if not f: abort(400)
    raw=f.stream.read(25*1024*1024+1)
    if len(raw)>25*1024*1024: return jsonify(error='Photo trop volumineuse (25 Mio maximum).'),413
    try:
        im=Image.open(BytesIO(raw)); fmt=im.format
        if fmt not in FORMATS or im.width*im.height>60_000_000: raise ValueError()
        im.load(); thumb=jpeg(im,400,72); pdf=jpeg(im,1000,60)
    except Exception: return jsonify(error='Image non prise en charge : JPEG, PNG ou WebP.'),400
    pid=str(uuid.uuid4()); prefix=f'{rid}/{pid}'; original=prefix+'.'+FORMATS[fmt]
    storage('POST',original,raw,Image.MIME[fmt]); storage('POST',prefix+'-thumb.jpg',thumb,'image/jpeg'); storage('POST',prefix+'-pdf.jpg',pdf,'image/jpeg')
    db('POST','esi_constat_photos','',[{'id':pid,'constat_id':str(rid),'categorie':category,'original_path':original,'mime':Image.MIME[fmt],'octets':len(raw),'sha256':hashlib.sha256(raw).hexdigest()}])
    return jsonify(ok=True,id=pid)

@bp.get('/constats/<uuid:rid>/photo/<uuid:pid>/<kind>')
def image(rid,pid,kind):
    get_report(rid)
    rows=db('GET','esi_constat_photos',f'id=eq.{q(pid)}&constat_id=eq.{q(rid)}') or []
    if not rows or kind not in ('original','thumb'): abort(404)
    p=rows[0]; path=p['original_path'] if kind=='original' else f'{rid}/{pid}-thumb.jpg'
    return send_file(BytesIO(storage('GET',path)),mimetype=p['mime'] if kind=='original' else 'image/jpeg')

@bp.post('/constats/<uuid:rid>/finish')
def finish(rid):
    r=get_report(rid)
    if r['statut']!='En cours': abort(409)
    if not photos(rid): abort(400)
    db('PATCH','esi_constats',f'id=eq.{q(rid)}&statut=eq.En%20cours',{'statut':'Terminé','observations':request.form.get('observations','')[:5000],'finished_at':datetime.now(timezone.utc).isoformat()})
    return redirect(url_for('constats.detail',rid=rid))

@bp.get('/constats/<uuid:rid>/pdf')
def export(rid):
    from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Image as RImage, PageBreak
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.lib.pagesizes import A4
    from xml.sax.saxutils import escape
    r=get_report(rid); ps=photos(rid); cat=request.args.get('categorie','')
    if cat: ps=[p for p in ps if p['categorie']==cat]
    out=BytesIO(); styles=getSampleStyleSheet(); story=[]
    def para(text,style='Normal'): return Paragraph(escape(str(text)),styles[style])
    story.extend([para('ESI FINE ART — CONSTAT PHOTOGRAPHIQUE','Title'),para(r['titre'],'Heading1')])
    for key in ('dossier','client','lieu','operateur','created_at','statut','observations'): story.extend([para(key.capitalize()+' : '+str(r.get(key) or '')),Spacer(1,8)])
    story.append(para(f'{len(ps)} photographies — version PDF réduite. Originaux disponibles dans ESI CONSTATS.'))
    story.append(para(request.url_root.rstrip('/')+url_for('constats.detail',rid=rid)))
    for i,p in enumerate(ps):
        if i%2==0: story.append(PageBreak())
        data=storage('GET',f"{rid}/{p['id']}-pdf.jpg"); im=Image.open(BytesIO(data)); w,h=im.size; scale=min(440/w,300/h)
        story.extend([para(f"Photo {i+1} — {p['categorie']}"),RImage(BytesIO(data),width=w*scale,height=h*scale),Spacer(1,10)])
    def footer(canvas,doc):
        canvas.setFont('Helvetica',9); canvas.drawString(40,25,'ESI CONSTATS | PDF optimise'); canvas.drawRightString(555,25,str(doc.page))
    SimpleDocTemplate(out,pagesize=A4,topMargin=35,bottomMargin=40).build(story,onFirstPage=footer,onLaterPages=footer); out.seek(0)
    return send_file(out,mimetype='application/pdf',as_attachment=True,download_name=f'constat-{rid}.pdf')
