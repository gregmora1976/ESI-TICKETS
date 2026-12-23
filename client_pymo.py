"""Portail Pierre Yovanovitch : client fixé côté serveur.

Les demandeurs internes restent en lecture seule ; le profil CLIENT_PYMO
et les administrateurs peuvent créer des demandes, sans accès opérationnel.
"""
import re, hmac, secrets
from uuid import uuid4
from io import BytesIO
from pathlib import Path
from urllib.parse import urlencode
from flask import Blueprint, current_app, g, request, abort, render_template, send_file, url_for, session, redirect, flash, get_flashed_messages
from PIL import Image, ImageOps
from pymo_scope import is_pymo

bp = Blueprint("client_pymo", __name__, url_prefix="/client-pymo")
CLIENT_NAME = "Pierre Yovanovitch"
PAGE_SIZE = 50
ARTICLE_FIELDS = (
    "esi_id,article_no,source_module,type_objet,reference,description,dossier,client,projet,"
    "longueur_cm,largeur_cm,hauteur_cm,poids_kg,statut_logistique,raw_json"
)
CONSTAT_FIELDS = (
    "id,client,dossier,titre,statut,created_at,finished_at,"
    "target_esi,target_kind,target_label,observations,lieu,operateur,deleted_at,historical_pending,historical_sha256"
)

def register_client_pymo(app, db_request, article_public, download_bytes):
    app.extensions["client_pymo_services"] = {
        "db": db_request, "article_public": article_public, "download": download_bytes
    }
    app.register_blueprint(bp)

@bp.before_request
def internal_preview_only():
    # Fail closed, even if the global authentication feature is disabled.
    user = getattr(g, "esi_user", None)
    if not user or user.get("profil") not in ("ADMIN", "DEMANDEUR", "CLIENT_PYMO"):
        abort(403)
    if request.method not in ("GET", "HEAD"):
        if request.endpoint != "client_pymo.nouvelle_demande" or request.method != "POST":
            abort(405)
        from client_pymo_create import can_create
        if not can_create(user): abort(403)
        if request.content_length is None or request.content_length>6*1024*1024:abort(413)
        token=session.get("esi_csrf")
        if not token or not hmac.compare_digest(token,request.form.get("csrf","")):abort(403)

@bp.context_processor
def portal_context():
    from client_pymo_create import can_create
    from pymo_trello_workflow import write_enabled
    return {'can_create':can_create(getattr(g,'esi_user',None)) and write_enabled(),
            'client_csrf':session.get('esi_csrf','')}

@bp.after_request
def no_cache(response):
    response.headers["Cache-Control"] = "private, no-store, max-age=0"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Robots-Tag"] = "noindex, nofollow"
    response.headers["Referrer-Policy"] = "same-origin"
    return response

def _services():
    return current_app.extensions["client_pymo_services"]

def _db(table, params):
    # The DB helper uses the server-only service key. Nothing is exposed to JS.
    return _services()["db"]("GET", table, urlencode(params)) or []

def _text(value):
    return str(value if value is not None else "").strip()

def _is_finished_pymo(row):
    return is_pymo(row.get("client")) and _text(row.get("statut")).casefold() == "terminé" and not row.get("deleted_at") and not row.get("historical_pending")

def _article_model(row):
    # Fail closed: require explicit ARTICLE technical type, then confirm métier.
    if not is_pymo(row.get("client")) or _text(row.get("type_objet")).upper() != "PRODUIT":
        return None
    raw = row.get("raw_json") if isinstance(row.get("raw_json"), dict) else {}
    if _text(row.get("source_module")).casefold() in ("fiche de caisse", "fiche de packing"):
        return None
    if _text(raw.get("source")).casefold() == "packing_ticket":
        return None
    public = _services()["article_public"](row)
    if _text(public.get("categorie_metier")).upper() != "ARTICLE":
        return None
    return public

def _safe_photo_path(row):
    raw = row.get("raw_json") if isinstance(row.get("raw_json"), dict) else {}
    path = _text(raw.get("photo_storage_path"))
    esi_id = _text(row.get("esi_id"))
    # Supported storage paths from the existing article photo uploader/importer.
    # No arbitrary storage object or supplied URL can be requested by the client.
    if re.fullmatch(r"article_photos/packing_list/[0-9a-f]{64}/[0-9a-f]{64}\.(?:jpg|jpeg|png|webp)", path, re.I):
        return path
    prefix = "article_photos/" + esi_id + "/"
    if path.startswith(prefix) and len(path) <= 500:
        name = path[len(prefix):]
        if "/" not in name and "\\" not in name and ".." not in name and re.fullmatch(r"[^\x00-\x1f]+\.(?:jpg|jpeg|png|webp)", name, re.I):
            return path
    return ""

def _article_view(row, public):
    # Only fields for the customer's own inventory. Never send raw_json,
    # transport/packing references, storage paths, pricing or internal history.
    keys = (
        "esi_id", "reference", "description", "dossier", "projet",
        "longueur_cm", "largeur_cm", "hauteur_cm", "poids_kg",
        "statut_logistique", "oeuvre_reference", "artiste", "oeuvre_titre",
        "oeuvre_technique", "oeuvre_date", "oeuvre_inventaire",
    )
    out = {k: _text(public.get(k)) for k in keys}
    out["has_photo"] = bool(_safe_photo_path(row))
    return out

def _search_filter(fields, term):
    # PostgREST quoted filter values: escape both delimiters and backslashes.
    # The fixed client/type/status filters are separate AND clauses.
    if not term:
        return None
    pattern = "*" + term.replace("\\", "\\\\").replace('"', '\\"') + "*"
    return "(" + ",".join(f'{field}.ilike."{pattern}"' for field in fields) + ")"

def _list_params(fields, filters, order, search_fields, q, page):
    params = {"select": fields, **filters, "order": order,
              "limit": PAGE_SIZE + 1, "offset": (page - 1) * PAGE_SIZE}
    value = _search_filter(search_fields, q)
    if value:
        params["or"] = value
    return params

def _page_args():
    q = _text(request.args.get("q", ""))[:100]
    try:
        page = max(1, min(10000, int(request.args.get("page", 1))))
    except (ValueError, TypeError):
        page = 1
    return q, page

def _report_view(row):
    from esi_constats import constat_ref
    keys = ("id", "dossier", "titre", "statut", "created_at", "finished_at",
            "target_esi", "target_kind", "target_label", "observations", "lieu")
    view = {k: _text(row.get(k)) for k in keys}
    view["reference"] = constat_ref(row)
    view["historical"] = bool(row.get("historical_sha256"))
    date_iso = view["finished_at"] or view["created_at"]
    view["date_fr"] = f"{date_iso[8:10]}/{date_iso[5:7]}/{date_iso[:4]}" if re.match(r"^\d{4}-\d{2}-\d{2}", date_iso) else "—"
    return view

def _get_article(esi_id):
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,80}", esi_id):
        abort(404)
    rows = _db("articles", {"select": ARTICLE_FIELDS, "client": "ilike.PYMO",
                            "type_objet": "eq.PRODUIT", "esi_id": "eq." + esi_id, "limit": 1})
    if not rows or _text(rows[0].get("esi_id")) != esi_id:
        abort(404)
    public = _article_model(rows[0])
    if public is None:
        abort(404)
    return rows[0], public

def _get_report(rid):
    rows = _db("esi_constats", {"select": CONSTAT_FIELDS, "client": "ilike.PYMO",
                                "statut": "eq.Terminé", "deleted_at": "is.null", "historical_pending": "eq.false", "id": "eq." + str(rid), "limit": 1})
    if not rows or str(rows[0].get("id")) != str(rid) or not _is_finished_pymo(rows[0]):
        abort(404)
    return rows[0]

def _get_photos(rid):
    from esi_constats import photos
    return [p for p in photos(rid) if str(p.get("constat_id")) == str(rid)]

def _get_photo(rid, pid):
    rows = _db("esi_constat_photos", {"id": "eq." + str(pid),
                                     "constat_id": "eq." + str(rid), "limit": 1})
    if not rows or str(rows[0].get("id")) != str(pid) or str(rows[0].get("constat_id")) != str(rid):
        abort(404)
    return rows[0]

def _photo_view(photo):
    from esi_constats import active_annotations
    return {"id": str(photo["id"]), "categorie": _text(photo.get("categorie")),
            "annotated": bool(active_annotations(photo))}

@bp.get("")
@bp.get("/")
def home():
    return render_template("client_pymo.html", view="home")

@bp.get("/demandes")
def demandes():
    from client_pymo_demands import list_demands, STATUS_LABEL, COLUMNS, board_demands
    from client_pymo_create import pending_requests
    from pymo_trello_workflow import board_key
    q,page=_page_args()
    status=_text(request.args.get("statut"))
    if status not in STATUS_LABEL:status="a_faire"
    mode="liste" if request.args.get("mode")=="liste" else "kanban"
    records=[];has_next=False;columns=[];counts={};pending=[]
    try:
        if mode=="liste":
            records,has_next=list_demands(_db,status,q,page,_search_filter)
        else:
            pages={}
            for key in COLUMNS:
                try:pages[key]=max(1,min(1000,int(request.args.get("p_"+key,1))))
                except (ValueError,TypeError):pages[key]=1
            columns=board_demands(_db,q,pages,_search_filter)
            if not q:
                counts=_services()["db"]("POST","rpc/esi_pymo_trello_counts","",{"p_board_key":board_key()},timeout=6) or {}
            for col in columns:
                col['count']=counts.get(col['key'])
                col['previous']=url_for('client_pymo.demandes',q=q,**{'p_'+k:(v-1 if k==col['key'] else v) for k,v in pages.items()})
                col['next']=url_for('client_pymo.demandes',q=q,**{'p_'+k:(v+1 if k==col['key'] else v) for k,v in pages.items()})
        unavailable=False
    except Exception:
        unavailable=True
    # Outbox unavailable must not hide existing historical cards.
    try:pending=pending_requests(_services()["db"],g.esi_user)
    except Exception:pending=[]
    return render_template("client_pymo.html",view="demandes",records=records,columns=columns,
                           statuses=STATUS_LABEL,status=status,q=q,page=page,mode=mode,
                           pending=pending,messages=get_flashed_messages(with_categories=True),
                           has_next=has_next,unavailable=unavailable),503 if unavailable else 200

@bp.route("/demandes/nouvelle", methods=["GET","POST"])
def nouvelle_demande():
    from client_pymo_create import can_create,validate,validate_attachment,create_request,INCOMING,PRIORITIES
    from pymo_trello_workflow import write_enabled
    if not can_create(g.esi_user):abort(403)
    if not write_enabled():abort(503)
    token=session.setdefault('esi_csrf',secrets.token_urlsafe(32))
    values={}
    error=''
    if request.method=='POST':
        values=request.form.to_dict()
        try:
            identifier,payload=validate(request.form)
            attachment=validate_attachment(request.files.get("document"))
            state=create_request(_services()["db"],g.esi_user,identifier,payload,attachment=attachment)
            if state=='synced':
                flash('Demande créée et synchronisée avec Trello.','ok')
            elif state=='refused':
                flash('Demande non transmise : vérifiez la configuration ou la priorité avec ESI.','warning')
            else:
                flash('Transmission à vérifier. Ne créez pas une seconde demande : contactez ESI avec la référence '+identifier+'.','warning')
            return redirect(url_for('client_pymo.demandes'),code=303)
        except ValueError as exc:error=str(exc)
        except Exception:error='Transmission non confirmée. Ne renvoyez pas la demande sans vérifier avec ESI.'
    else:
        selected=request.args.get('colonne','a_faire')
        values={'column':selected if selected in INCOMING else 'a_faire','priority':'normal'}
    return render_template('client_pymo.html',view='nouvelle_demande',incoming=INCOMING,priorities=PRIORITIES,
                           form_values=values,request_id=values.get('request_id') or str(uuid4()),csrf=token,error=error)

@bp.get("/demandes/<int:ticket_no>")
def demande_detail(ticket_no):
    from client_pymo_demands import get_demand
    try:
        demand = get_demand(_db, ticket_no)
    except Exception:
        abort(503)
    if demand is None:
        abort(404)
    return render_template("client_pymo.html", view="demande", demand=demand)

@bp.get("/articles")
def articles():
    q, page = _page_args()
    params = _list_params(ARTICLE_FIELDS, {"client":"ilike.PYMO", "type_objet":"eq.PRODUIT"},
                          "article_no.desc,esi_id.asc",
                          ("esi_id","reference","description","dossier","projet"), q, page)
    rows = _db("articles", params)
    records = []
    for row in rows[:PAGE_SIZE]:
        public = _article_model(row)
        if public is not None:
            records.append(_article_view(row, public))
    return render_template("client_pymo.html", view="articles", records=records,
                           q=q, page=page, has_next=len(rows) > PAGE_SIZE)

@bp.get("/articles/<esi_id>")
def article_detail(esi_id):
    row, public = _get_article(esi_id)
    return render_template("client_pymo.html", view="article", article=_article_view(row, public))

@bp.get("/articles/<esi_id>/photo")
def article_photo(esi_id):
    row, _ = _get_article(esi_id)
    path = _safe_photo_path(row)
    if not path:
        abort(404)
    try:
        data = _services()["download"](path)
        if len(data) > 40_000_000:
            abort(413)
        with Image.open(BytesIO(data)) as original:
            if original.width * original.height > 50_000_000:
                abort(413)
            image = ImageOps.exif_transpose(original).convert("RGB")
            image.thumbnail((1800, 1800), Image.Resampling.LANCZOS)
            out = BytesIO()
            image.save(out, "JPEG", quality=86, optimize=True)
            out.seek(0)
    except (OSError, ValueError):
        abort(404)
    return send_file(out, mimetype="image/jpeg")

def _constat_history():
    """Only index authorized reports. Fetch photo metadata in batches, never storage paths."""
    from esi_constats import discarded_category
    records = []
    offset = 0
    while True:
        batch = _db("esi_constats", {
            "select": "id,client,dossier,titre,statut,created_at,finished_at,target_esi,target_kind,target_label,lieu,deleted_at,historical_pending",
            "client": "ilike.PYMO", "statut": "eq.Terminé", "deleted_at": "is.null", "historical_pending": "eq.false",
            "order": "finished_at.desc.nullslast,created_at.desc,id.asc",
            "limit": PAGE_SIZE, "offset": offset,
        })
        index = {}
        for row in batch:
            if _is_finished_pymo(row):
                record = _report_view(row)
                record.update(photo_count=0, anomalies=0)
                index[record["id"]] = record
        start = 0
        while index:
            images = _db("esi_constat_photos", {
                "select": "id,constat_id,categorie",
                "constat_id": "in.(" + ",".join(index) + ")",
                "order": "created_at.asc,id.asc", "limit": 500, "offset": start,
            })
            for image in images:
                report = index.get(str(image.get("constat_id")))
                if report and not discarded_category(image.get("categorie")):
                    report.setdefault("cover", image["id"])
                    report["photo_count"] += 1
                    if image.get("categorie") == "Anomalies":
                        report["anomalies"] += 1
            if len(images) < 500:
                break
            start += len(images)
        records.extend(index.values())
        if len(batch) < PAGE_SIZE:
            return records
        offset += len(batch)


@bp.get("/constats")
def constats():
    from uuid import UUID
    if "panel" in request.args:
        try:
            rid = UUID(request.args["panel"])
        except ValueError:
            abort(404)
        report = _report_view(_get_report(rid))
        images = [_photo_view(p) for p in _get_photos(rid)]
        categories = list(dict.fromkeys(p["categorie"] for p in images))
        return render_template("pymo_constat_panel.html", r=report, photos=images,
                               categories=categories, ref=report["reference"])
    return render_template("pymo_constats.html", reports=_constat_history())

@bp.get("/constats/<uuid:rid>")
def constat_detail(rid):
    row = _get_report(rid)
    images = [_photo_view(p) for p in _get_photos(rid)]
    return render_template("client_pymo.html", view="constat", report=_report_view(row), photos=images)

@bp.get("/constats/<uuid:rid>/photo/<uuid:pid>/<kind>")
def constat_photo(rid, pid, kind):
    _get_report(rid)
    if kind not in ("thumb", "full", "unmarked"):
        abort(404)
    from esi_constats import photo_jpeg, active_annotations
    photo = _get_photo(rid, pid)
    from esi_constats import discarded_category
    if discarded_category(photo.get("categorie")):
        abort(404)
    if kind == "unmarked":
        if not active_annotations(photo):
            abort(404)
        return send_file(BytesIO(photo_jpeg(rid, photo, "editor")), mimetype="image/jpeg")
    variant = "thumb" if kind == "thumb" else ("annotated" if active_annotations(photo) else "pdf")
    return send_file(BytesIO(photo_jpeg(rid, photo, variant)), mimetype="image/jpeg")

@bp.get("/constats/<uuid:rid>/pdf")
def constat_pdf(rid):
    from esi_constats import photo_jpeg, constat_ref
    from esi_constats.pdf import build_pdf
    row = dict(_get_report(rid))
    row["client"] = CLIENT_NAME
    images = _get_photos(rid)
    output = build_pdf(row, images, lambda photo: photo_jpeg(rid, photo, "pdf"),
                       Path(current_app.static_folder) / "logo.png",
                       url_for("client_pymo.constat_detail", rid=rid, _external=True))
    return send_file(output, mimetype="application/pdf", as_attachment=True,
                     download_name=constat_ref(row) + ".pdf")

