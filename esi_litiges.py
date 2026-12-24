"""Service qualité : collecte de courriels sans IA, réservée aux administrateurs."""
import hashlib
import hmac
import os
import re
from datetime import datetime, date, timezone
from urllib.parse import urlencode
from uuid import UUID

from flask import abort, g, jsonify, redirect, render_template, request, session

from esi_litiges_prefill import resolve_client, suggest_mail
from esi_litiges_classification import NATURES, ACTIVITES, COLLECTOR_CATEGORIES, confirmed_list
from esi_litiges_reporting import register_quality_reporting
from esi_qualite_terrain import terrain_data

MAX_MAIL = 2 * 1024 * 1024
PREFIX = re.compile(r'^\s*(?:TR|FW|FWD|RE|RÉP)\s*:\s*', re.I)
SUBJECT = re.compile(r'^(?:LITIGE|ANOMALIE)(?:\s|$|[-:–—])', re.I)
HEX = re.compile(r'[a-f0-9]{64}')
CATEGORIES = NATURES
STATUSES = ("Ouvert", "En cours", "Clôturé")


def normalize_subject(subject):
    subject = subject.strip()
    while True:
        normalized = PREFIX.sub('', subject, count=1)
        if normalized == subject:
            return subject
        subject = normalized


def string(value, limit, required=False):
    if not isinstance(value, str) or len(value) > limit or '\x00' in value or (required and not value.strip()):
        raise ValueError("Champ texte invalide ou trop long.")
    return value


def validate_mail(data):
    if not isinstance(data, dict) or type(data.get("format_version")) is not int or data["format_version"] not in (1, 2):
        raise ValueError("Format de mail non reconnu.")
    original = string(data.get("objet"), 1000, True)
    subject = normalize_subject(original)
    if not SUBJECT.match(subject):
        raise ValueError("Objet hors périmètre du signalement qualité.")
    source_id = string(data.get("id_import"), 64, True)
    if not HEX.fullmatch(source_id):
        raise ValueError("Identifiant import invalide.")
    mid = string(data.get("message_id", ""), 2048).strip()
    if mid and hashlib.sha256(("message:" + mid).encode()).hexdigest() != source_id:
        raise ValueError("Identifiant incohérent.")
    if not mid:
        store = string(data.get("outlook_store_id", ""), 8192, True)
        entry = string(data.get("outlook_entry_id", ""), 8192, True)
        if hashlib.sha256(("entry:" + store + ":" + entry).encode()).hexdigest() != source_id:
            raise ValueError("Identifiant incohérent.")
    received = string(data.get("date_reception"), 64, True)
    try:
        # V1.1 n'indique pas le fuseau. Conserver la valeur originale sans en inventer un.
        datetime.fromisoformat(received.replace("Z", "+00:00"))
    except ValueError:
        raise ValueError("Date de réception invalide.") from None
    body = string(data.get("contenu_texte"), 500_000)
    refs = data.get("references_suggerees") or {}
    if not isinstance(refs, dict):
        raise ValueError("Références invalides.")
    suggestions = {}
    for key, pattern in (("dossiers", r"\d{5,8}"), ("articles", r"ESI-\d{1,12}")):
        values = refs.get(key, [])
        if not isinstance(values, list) or len(values) > 200 or any(not isinstance(v,str) or not re.fullmatch(pattern,v) for v in values):
            raise ValueError("Références invalides.")
        suggestions[key] = list(dict.fromkeys(values))
    cats = data.get("categories_suggerees", [])
    if not isinstance(cats, list) or any(not isinstance(v,str) or v not in COLLECTOR_CATEGORIES for v in cats):
        raise ValueError("Catégories invalides.")
    attachments = data.get("pieces_jointes", [])
    if not isinstance(attachments, list) or len(attachments) > 200:
        raise ValueError("Pièces jointes invalides.")
    names = []
    for item in attachments:
        if not isinstance(item, dict):
            raise ValueError("Pièce jointe invalide.")
        size = item.get("octets")
        if type(size) is not int or size < 0:
            raise ValueError("Taille de pièce jointe invalide.")
        names.append({"nom": string(item.get("nom_original"), 1024, True), "octets": size,
                      "inline_possible": item.get("inline_possible") is True})
    return {"id_import": source_id, "objet": original, "objet_normalise": subject,
            "date_reception": received, "declarant_nom": string(data.get("declarant_nom", ""), 512),
            "declarant_adresse": string(data.get("declarant_adresse", ""), 1024),
            "contenu_texte": body, "references_suggerees": suggestions,
            "categories_suggerees": list(dict.fromkeys(cats)), "pieces_jointes": names}


DETAIL_FIELDS = {"client":300,"description":20000,"etablissement":300}

def confirmed_details(form):
    result={key:string(form.get(key,"").strip(),size) for key,size in DETAIL_FIELDS.items()}
    incident=form.get("date_incident","").strip()
    if incident:
        incident=date.fromisoformat(incident).isoformat()
    result["date_incident"]=incident
    return result


def confirmed_categories(form):
    return confirmed_list(form,"categories",NATURES,("Autre",))


def confirmed_activities(form):
    return confirmed_list(form,"activites",ACTIVITES)


def register_litiges(app, db):
    table = "qualite_mails"
    cases = "qualite_litiges"

    def admin(write=False):
        user = getattr(g, "esi_user", None) or {}
        if user.get("profil") != "ADMIN" or not user.get("id"):
            abort(403)
        if write:
            token = session.get("esi_csrf", "")
            if not token or not hmac.compare_digest(token, request.form.get("csrf", "")):
                abort(403)
        return user

    register_quality_reporting(app,db,admin)

    def insert(data):
        row = validate_mail(data)
        rows = db("POST", table, "on_conflict=id_import", [row],
                  prefer="resolution=ignore-duplicates,return=representation")
        return {"ok": True, "id_import": row["id_import"], "duplicate": not bool(rows)}

    def api_error(message, status):
        return jsonify(ok=False, error=message), status, {"Cache-Control":"no-store"}

    @app.post("/api/litiges/import")
    def qualite_mail_import():
        # This exact route bypasses session auth. Fail closed without configured token.
        expected = os.environ.get("ESI_LITIGES_IMPORT_TOKEN", "")
        supplied = request.headers.get("Authorization", "")
        if os.environ.get("ESI_AUTH_ENABLED", "").strip() != "1" or len(expected) < 32:
            return api_error("Import désactivé.", 503)
        if not hmac.compare_digest(("Bearer " + expected).encode(), supplied.encode()):
            return api_error("Accès non autorisé.", 401)
        if request.content_length is None or request.content_length > MAX_MAIL:
            return api_error("Taille de requête non autorisée.", 413)
        try:
            result = insert(request.get_json(silent=True))
            return jsonify(result), 200 if result["duplicate"] else 201, {"Cache-Control":"no-store"}
        except ValueError as exc:
            return api_error(str(exc), 400)
        except Exception:
            return api_error("Import indisponible.", 503)

    @app.get("/litiges")
    def qualite_index():
        admin()
        try:
            page = max(1, min(100000, int(request.args.get("page", "1"))))
        except ValueError:
            abort(400)
        try:
            rows = db("GET", table, urlencode({"select":"id_import,objet,date_reception,declarant_nom,references_suggerees,categories_suggerees,litige_id",
                "litige_id":"is.null","supprime_at":"is.null","order":"created_at.desc,id_import.asc","limit":51,"offset":(page-1)*50})) or []
            dossiers = db("GET", cases, "select=id,numero,titre,dossier,client,date_incident,statut,categorie,categories,activites,classification_confirmee&supprime_at=is.null&order=created_at.desc&limit=100") or []
        except Exception:
            return "Service qualité indisponible. Vérifier la migration SQL.", 503
        return render_template("esi_litiges.html", mails=rows[:50], cases=dossiers, page=page, more=len(rows)>50, csrf=session.get("esi_csrf","")), 200, {"Cache-Control":"private, no-store"}

    def trash_target(kind, ident):
        if kind == "mail" and HEX.fullmatch(ident):
            return table, "id_import=eq."+ident+"&litige_id=is.null"
        if kind == "litige":
            try:
                return cases, "id=eq."+str(UUID(ident))
            except ValueError:
                pass
        abort(404)

    @app.get("/litiges/corbeille")
    def qualite_trash():
        admin()
        try:
            page=max(1,min(100000,int(request.args.get("page","1"))))
        except ValueError:
            abort(400)
        filters={"supprime_at":"not.is.null","order":"supprime_at.desc","limit":51,"offset":(page-1)*50}
        try:
            mails=db("GET",table,urlencode({**filters,"select":"id_import,objet,date_reception,supprime_at","litige_id":"is.null","order":"supprime_at.desc,id_import.asc"})) or []
            dossiers=db("GET",cases,urlencode({**filters,"select":"id,numero,titre,dossier,supprime_at","order":"supprime_at.desc,id.asc"})) or []
        except Exception:
            return "Corbeille indisponible.",503
        return render_template("esi_litiges.html", trash=True, mails=mails[:50], cases=dossiers[:50], page=page,
                               more=len(mails)>50 or len(dossiers)>50, csrf=session.get("esi_csrf","")),200,{"Cache-Control":"private, no-store"}

    @app.get("/litiges/supprimer/<kind>/<ident>")
    def qualite_confirm_delete(kind,ident):
        admin()
        target,query=trash_target(kind,ident)
        select="objet" if kind=="mail" else "titre,numero"
        try:
            rows=db("GET",target,query+"&supprime_at=is.null&select="+select+"&limit=1") or []
        except Exception:
            return "Service qualité indisponible.",503
        if not rows:
            abort(404)
        title=rows[0]["objet"] if kind=="mail" else "LIT-"+str(rows[0]["numero"])+" · "+rows[0]["titre"]
        return render_template("esi_litiges.html", confirm_delete=True, kind=kind, ident=ident, title=title,
                               csrf=session.get("esi_csrf","")),200,{"Cache-Control":"private, no-store"}

    @app.post("/litiges/supprimer/<kind>/<ident>")
    def qualite_delete(kind,ident):
        user=admin(True)
        target,query=trash_target(kind,ident)
        try:
            updated=db("PATCH",target,query+"&supprime_at=is.null",
                       {"supprime_at":datetime.now(timezone.utc).isoformat(),"supprime_par":str(user["id"])},prefer="return=representation")
        except Exception:
            return "Suppression indisponible.",503
        if not updated:
            abort(404)
        return redirect("/litiges",code=303)

    @app.post("/litiges/restaurer/<kind>/<ident>")
    def qualite_restore(kind,ident):
        admin(True)
        target,query=trash_target(kind,ident)
        try:
            updated=db("PATCH",target,query+"&supprime_at=not.is.null",
                       {"supprime_at":None,"supprime_par":None},prefer="return=representation")
        except Exception:
            return "Restauration indisponible.",503
        if not updated:
            abort(404)
        return redirect("/litiges/corbeille",code=303)

    @app.get("/litiges/dossier/<uuid:case_id>")
    def qualite_case(case_id):
        admin()
        try:
            rows = db("GET", cases, "id=eq."+str(case_id)+"&supprime_at=is.null&limit=1") or []
            mails = db("GET", table, "select=id_import,objet,date_reception,declarant_nom&litige_id=eq."+str(case_id)+"&supprime_at=is.null&order=created_at.asc&limit=500") or []
        except Exception:
            return "Service qualité indisponible.", 503
        if not rows:
            abort(404)
        return render_template("esi_litiges.html", case=rows[0], mails=mails, statuses=STATUSES, categories=CATEGORIES, activities=ACTIVITES,
                               csrf=session.get("esi_csrf","")), 200, {"Cache-Control":"private, no-store"}

    @app.post("/litiges/dossier/<uuid:case_id>/statut")
    def qualite_case_status(case_id):
        admin(True)
        status = request.form.get("statut", "")
        if status not in STATUSES:
            abort(400)
        try:
            updated = db("PATCH", cases, "id=eq."+str(case_id)+"&supprime_at=is.null", {"statut":status}, prefer="return=representation")
        except Exception:
            return "Modification indisponible.", 503
        if not updated:
            abort(404)
        return redirect("/litiges/dossier/"+str(case_id), code=303)

    @app.post("/litiges/dossier/<uuid:case_id>/infos")
    def qualite_case_infos(case_id):
        admin(True)
        try:
            details=confirmed_details(request.form)
            details["date_incident"]=details["date_incident"] or None
            details["titre"]=string(request.form.get("titre","").strip(),300,True)
            details["dossier"]=string(request.form.get("dossier","").strip(),100)
            selected=confirmed_categories(request.form)
            details["categorie"]=selected[0]
            details["categories"]=selected
            details["activites"]=confirmed_activities(request.form)
            details["classification_confirmee"]=True
        except ValueError:
            abort(400)
        try:
            updated=db("PATCH",cases,"id=eq."+str(case_id)+"&supprime_at=is.null",details,prefer="return=representation")
        except Exception:
            return "Modification indisponible.",503
        if not updated:
            abort(404)
        return redirect("/litiges/dossier/"+str(case_id),code=303)

    @app.get("/litiges/mail/<mail_id>")
    def qualite_detail(mail_id):
        admin()
        if not HEX.fullmatch(mail_id):
            abort(404)
        try:
            rows = db("GET", table, "id_import=eq."+mail_id+"&supprime_at=is.null&limit=1") or []
            dossiers = db("GET", cases, "select=id,numero,titre,dossier,client,date_incident,statut,categorie,categories,activites,classification_confirmee&supprime_at=is.null&order=created_at.desc&limit=100") or []
        except Exception:
            return "Service qualité indisponible.", 503
        if not rows:
            abort(404)
        mail=rows[0]
        if mail.get("litige_id"):
            try:
                linked=db("GET",cases,"select=id&id=eq."+str(UUID(mail["litige_id"]))+"&supprime_at=is.null&limit=1") or []
            except Exception:
                return "Service qualité indisponible.",503
            if not linked:
                abort(404)
        prefill=suggest_mail(mail)
        terrain=terrain_data(mail)
        if terrain:
            # Terrain buttons describe the object/subject, not the formal nature of the loss.
            # Only unambiguous equivalences are proposed; the administrator qualifies the rest.
            declared=terrain.get("categories", [])
            direct={"SECURITE":"Sécurité","AUTRE":"Autre"}
            mapped=[direct.get(c,c) for c in declared if c in NATURES or c in direct]
            categories=list(dict.fromkeys(mapped + prefill.get("categories", [])))
            prefill.update(description=mail.get("contenu_texte", ""),
                           categories=[c for c in categories if c in NATURES],
                           activites=[a for a in terrain.get("activites", []) if a in ACTIVITES],
                           message_source="Déclaration terrain : natures signalées à qualifier par le service qualité",
                           date_incident="", date_source="", etablissement="", lieu_source="")
        refs=(mail.get("references_suggerees") or {}).get("dossiers",[])
        dossier=request.args.get("dossier",refs[0] if len(refs)==1 else "").strip()
        if len(dossier)>100:
            abort(400)
        clients,source=resolve_client(db,dossier) if not mail.get("litige_id") else ([],"")
        prefill.update(dossier=dossier,client=clients[0] if len(clients)==1 else "",clients=clients,client_source=source)
        return render_template("esi_litiges.html", mail=mail, cases=dossiers, categories=CATEGORIES, activities=ACTIVITES, prefill=prefill,
                               csrf=session.get("esi_csrf","")), 200, {"Cache-Control":"private, no-store"}

    @app.post("/litiges/mail/<mail_id>/qualifier")
    def qualite_qualifier(mail_id):
        user = admin(True)
        if not HEX.fullmatch(mail_id):
            abort(404)
        try:
            existing = request.form.get("existing", "").strip()
            case_id = str(UUID(existing)) if existing else None
            title = string(request.form.get("titre", "").strip(), 300, not case_id)
            dossier = string(request.form.get("dossier", "").strip(), 100)
            selected=confirmed_categories(request.form) if not case_id else ["Autre"]
            category=selected[0]
            details=confirmed_details(request.form) if not case_id else {}
            if not case_id:
                details["categories"]=selected
                details["activites"]=confirmed_activities(request.form)
            db("POST", "rpc/qualite_qualifier_mail_v2", "", {"p_mail":mail_id,"p_case":case_id,
                "p_titre":title,"p_dossier":dossier,"p_categorie":category,"p_user":str(user["id"]),"p_details":details})
        except ValueError:
            abort(400)
        except Exception:
            return "Qualification indisponible ou mail déjà rattaché. Recharger la fiche.", 409
        return redirect("/litiges", code=303)

