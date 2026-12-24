"""Mobile incident intake. Reuses the existing admin-only qualification inbox."""
import hashlib
import hmac
import io
import json
import os
import re
import secrets
from datetime import datetime, timezone
from urllib.request import Request, urlopen
from uuid import UUID, uuid4

from flask import abort, g, jsonify, render_template, request, session, Response
from esi_litiges_classification import NATURES, ACTIVITES, confirmed_list
from esi_litiges_prefill import resolve_client
from esi_operateur_home import current_operator, operator_identity_page

BUCKET = "qualite-terrain"
ROLES = {"OPERATEUR", "ADMIN"}
TERRAIN_NATURES = ("CAISSE", "DOCUMENTS", "MATERIEL", "CAMION", "SECURITE", "OEUVRE", "AUTRE")
MAX_PHOTOS = 3
MAX_REQUEST = 25 * 1024 * 1024
MAX_IMAGE = 8 * 1024 * 1024
HEX = re.compile(r"[a-f0-9]{64}")


def identity():
    user = getattr(g, "esi_user", None) or {}
    if not user.get("id") or user.get("profil") not in ROLES:
        abort(403)
    return user


def terrain_data(row):
    refs = row.get("references_suggerees") or {}
    return refs.get("terrain") if isinstance(refs, dict) else None


def make_report_id(user_id, nonce):
    return hashlib.sha256(f"terrain:{user_id}:{UUID(nonce)}".encode()).hexdigest()


def validate_report(form):
    dossier = form.get("dossier", "").strip()
    if dossier and not re.fullmatch(r"[0-9]{5,8}", dossier):
        raise ValueError("Le numéro de dossier doit comporter 5 à 8 chiffres.")
    # Preserve submissions from a previous page still open during deployment.
    categories = confirmed_list(form, "categories", TERRAIN_NATURES + NATURES)
    if any(c in TERRAIN_NATURES for c in categories) and any(c in NATURES for c in categories):
        raise ValueError("Actualisez le formulaire : catégories incompatibles.")
    if not categories:
        raise ValueError("Sélectionnez au moins une nature d’anomalie.")
    activities = confirmed_list(form, "activites", ACTIVITES)
    description = form.get("description", "").strip()
    reference = form.get("packing_reference", form.get("reference", "")).strip()
    if len(description) > 20000 or len(reference) > 100 or "\x00" in description + reference:
        raise ValueError("Description ou référence trop longue.")
    return dossier, categories, activities, description, reference


def storage_request(method, path, body=None, headers=None, limit=None):
    base = os.environ.get("SUPABASE_URL", "").rstrip("/")
    key = os.environ.get("SUPABASE_SERVICE_KEY", "")
    if not base.startswith("https://") or not key:
        raise RuntimeError("Storage unavailable")
    req = Request(base + "/storage/v1/" + path, data=body, method=method,
                  headers={"Authorization": "Bearer " + key, "apikey": key, **(headers or {})})
    with urlopen(req, timeout=30) as resp:
        return resp.read(limit) if limit else resp.read()


def private_bucket():
    info = json.loads(storage_request("GET", "bucket/" + BUCKET))
    if info.get("public") is not False:
        raise RuntimeError("Private quality bucket required")


def compress_image(file):
    # Re-encode supported raster images; no metadata, executable content or original filenames.
    from PIL import Image, ImageOps, UnidentifiedImageError
    raw = file.stream.read(MAX_IMAGE + 1)
    if len(raw) > MAX_IMAGE:
        raise ValueError("Une photo dépasse 8 Mo.")
    try:
        with Image.open(io.BytesIO(raw)) as im:
            if im.format not in {"JPEG", "PNG", "WEBP"} or im.width * im.height > 32_000_000:
                raise ValueError("Photo non prise en charge : utilisez JPEG, PNG ou WebP.")
            im = ImageOps.exif_transpose(im)
            im.thumbnail((1800, 1800))
            out = io.BytesIO()
            im.convert("RGB").save(out, "JPEG", quality=83, optimize=True)
            return out.getvalue()
    except (OSError, UnidentifiedImageError, Image.DecompressionBombError):
        raise ValueError("Photo illisible : utilisez JPEG, PNG ou WebP.") from None


def photo_files(files):
    bon = [f for f in files.getlist("photo_bon") if f.filename]
    litige = [f for f in files.getlist("photo_litige") if f.filename]
    legacy = [f for f in files.getlist("photos") if f.filename]
    if len(bon)>1 or len(litige)>2 or len(bon)+len(litige)+len(legacy)>MAX_PHOTOS or (legacy and (bon or litige)):
        raise ValueError("Trois photos maximum : un bon et deux photos de l’anomalie.")
    return [(f,"bon") for f in bon] + [(f,"litige") for f in litige] + [(f,"photo") for f in legacy]


def save_photos(report_id, files):
    if len(files) > MAX_PHOTOS:
        raise ValueError("Ajoutez au maximum trois photos.")
    images = [(compress_image(file), kind) for file,kind in files]
    if images:
        private_bucket()
    result = []
    incident_index = 0
    for index, (content, kind) in enumerate(images):
        digest = hashlib.sha256(content).hexdigest()
        path = f"{report_id}/{digest}.jpg"
        storage_request("POST", "object/" + BUCKET + "/" + path, content,
                        {"Content-Type": "image/jpeg", "x-upsert": "true"})
        if kind == "litige":
            incident_index += 1
        label = "Photo du bon" if kind == "bon" else f"Photo de l’anomalie {incident_index}" if kind == "litige" else f"Photo {index + 1}"
        result.append({"nom": label + ".jpg", "type": kind, "octets": len(content), "terrain_path": path})
    return result


def register_terrain(app, db):
    @app.get("/qualite-terrain")
    def qualite_terrain():
        user = identity()
        if not session.get("esi_csrf"):
            session["esi_csrf"] = secrets.token_urlsafe(32)
        operator = current_operator()
        if not operator:
            return operator_identity_page(user, session["esi_csrf"], "Qualité terrain")
        return render_template("qualite_terrain.html", categories=TERRAIN_NATURES, activities=ACTIVITES, operator=operator,
                               csrf=session["esi_csrf"], nonce=str(uuid4()), user=user,
                               initial_dossier=request.args.get("dossier", "")[:8],
                               initial_reference=request.args.get("reference", "")[:100]), 200, {"Cache-Control": "private, no-store"}

    @app.get("/api/qualite-terrain/client")
    def qualite_terrain_client():
        identity()
        if not current_operator():
            return jsonify(ok=False, error="Identifiez l’opérateur."), 403
        dossier = request.args.get("dossier", "")
        if not re.fullmatch(r"[0-9]{5,8}", dossier):
            return jsonify(ok=False, error="Numéro de dossier invalide."), 400
        names, source = resolve_client(db, dossier)
        return jsonify(ok=True, client=names[0] if len(names) == 1 else "", ambiguous=len(names) > 1,
                       unavailable=source == "Recherche client indisponible"), 200, {"Cache-Control": "private, no-store"}

    @app.post("/api/qualite-terrain")
    def qualite_terrain_submit():
        user = identity()
        token = session.get("esi_csrf", "")
        if not token or not hmac.compare_digest(token, request.headers.get("X-ESI-CSRF", "")):
            abort(403)
        operator = current_operator()
        if not operator:
            return jsonify(ok=False, error="Identifiez l’opérateur avant d’envoyer."), 403
        if request.content_length is None or request.content_length > MAX_REQUEST:
            return jsonify(ok=False, error="Taille maximale : 25 Mo."), 413
        # Protect an older tab against misattribution if a colleague changed identity.
        if request.form.get("operator_name") != operator:
            return jsonify(ok=False, error="L’opérateur a changé. Rechargez la page pour vérifier votre identité."), 409
        try:
            report_id = make_report_id(str(user["id"]), request.form.get("nonce", ""))
            dossier, cats, acts, description, reference = validate_report(request.form)
            files = photo_files(request.files)
        except (ValueError, AttributeError) as exc:
            return jsonify(ok=False, error=str(exc)), 400
        try:
            # Retry safe even when the response was lost. Report ID is scoped to the logged-in user.
            existing = db("GET", "qualite_mails", "select=id_import,declarant_nom&id_import=eq." + report_id + "&limit=1") or []
            if existing:
                if existing[0].get("declarant_nom") != operator:
                    return jsonify(ok=False, error="Ce signalement appartient à un autre opérateur."), 409
                return jsonify(ok=True, numero=report_id[:12].upper(), duplicate=True)
            photos = save_photos(report_id, files)
            now = datetime.now(timezone.utc).isoformat()
            title = "Signalement terrain · " + (dossier or "Sans dossier") + " · " + cats[0]
            refs = {"dossiers": [dossier] if dossier else [],
                    "articles": [reference] if "packing_reference" not in request.form and re.fullmatch(r"ESI-[0-9]{1,12}", reference) else [],
                    "terrain": {"user_id": str(user["id"]), "operateur": operator, "categories": cats, "activites": acts,
                                "reference": reference,
                                "reference_type": "packing" if "packing_reference" in request.form else "legacy"}}
            row = {"id_import": report_id, "objet": title, "objet_normalise": title,
                   "date_reception": now, "declarant_nom": operator,
                   "declarant_adresse": "", "contenu_texte": description, "references_suggerees": refs,
                   "categories_suggerees": [], "pieces_jointes": photos}
            inserted = db("POST", "qualite_mails", "on_conflict=id_import", [row],
                          prefer="resolution=ignore-duplicates,return=representation")
            if not inserted:
                # A concurrent retry may have won. Never acknowledge a missing row.
                exists = db("GET", "qualite_mails", "select=id_import,declarant_nom&id_import=eq." + report_id + "&limit=1") or []
                if not exists:
                    raise RuntimeError("Report insertion not confirmed")
                if exists[0].get("declarant_nom") != operator:
                    return jsonify(ok=False, error="Ce signalement appartient à un autre opérateur."), 409
            return jsonify(ok=True, numero=report_id[:12].upper(), duplicate=not bool(inserted)), 201 if inserted else 200, {"Cache-Control": "private, no-store"}
        except ValueError as exc:
            return jsonify(ok=False, error=str(exc)), 400
        except Exception:
            app.logger.exception("Quality terrain intake unavailable")
            return jsonify(ok=False, error="Envoi non confirmé. Gardez le formulaire ouvert et réessayez."), 503

    @app.get("/litiges/terrain/<report_id>/photo/<int:index>")
    def qualite_terrain_photo(report_id, index):
        user = identity()
        if user["profil"] != "ADMIN" or not HEX.fullmatch(report_id) or not 0 <= index < MAX_PHOTOS:
            abort(404)
        rows = db("GET", "qualite_mails", "select=references_suggerees,pieces_jointes,litige_id&id_import=eq." + report_id + "&supprime_at=is.null&limit=1") or []
        if not rows or not terrain_data(rows[0]):
            abort(404)
        linked = rows[0].get("litige_id")
        if linked and not db("GET", "qualite_litiges", "select=id&id=eq." + str(UUID(linked)) + "&supprime_at=is.null&limit=1"):
            abort(404)
        photos = rows[0].get("pieces_jointes") or []
        if index >= len(photos):
            abort(404)
        path = photos[index].get("terrain_path", "")
        if not re.fullmatch(report_id + r"/[0-9a-f]{64}\.jpg", path):
            abort(404)
        try:
            private_bucket()
            content = storage_request("GET", "object/authenticated/" + BUCKET + "/" + path, limit=MAX_IMAGE+1)
            if len(content) > MAX_IMAGE:
                raise RuntimeError("Image too large")
            return Response(content, mimetype="image/jpeg", headers={"Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"})
        except Exception:
            app.logger.exception("Quality photo unavailable")
            return "Photo indisponible.", 503
