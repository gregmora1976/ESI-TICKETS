"""Accueil métier : lecture seule, sans appels aux API de migration des tickets."""
from urllib.parse import urlencode

from flask import abort, g, render_template, url_for, make_response

DESKTOP = {"DEMANDEUR", "GESTIONNAIRE", "ADMIN"}
PRODUCTION = ("Fiche de caisse", "Demande de devis", "Demande Aller voir")
ACTIVE = ("Demande créée", "En cours")
LIMIT = 50

def _literal(value):
    # Littéral PostgREST entre guillemets, puis encodage URL par urlencode.
    return '"' + str(value).replace("\\", "\\\\").replace('"', '\\"') + '"'

def recent_tickets(db_request, role, email):
    if role not in ("DEMANDEUR", "GESTIONNAIRE"):
        return []
    email = str(email or "").strip().lower()
    if role == "DEMANDEUR" and not email:
        return []
    params = {
        "select": "id,module,status,dossier,ref,preteur,created_at,author:raw_json->>created_by_email,circuit:raw_json->>circuitCaisse",
        "order": "created_at.desc,id.asc",
        "limit": str(LIMIT),
    }
    if role == "DEMANDEUR":
        params["raw_json->>created_by_email"] = "eq." + _literal(email)
    else:
        params["module"] = "in.(" + ",".join(_literal(x) for x in PRODUCTION) + ")"
        params["status"] = "in.(" + ",".join(_literal(x) for x in ACTIVE) + ")"
        params["or"] = "(raw_json->>circuitCaisse.is.null,raw_json->>circuitCaisse.neq.DECO)"
    rows = db_request("GET", "tickets", urlencode(params), timeout=5) or []
    # Défense en profondeur : l'accueil ne rend jamais une demande d'un autre auteur,
    # ni une demande Déco dans la file de traitement gestionnaire.
    result = []
    for row in rows[:LIMIT]:
        if role == "DEMANDEUR":
            if str(row.get("author") or "").strip().lower() != email:
                continue
        elif row.get("module") not in PRODUCTION or row.get("status") not in ACTIVE or row.get("circuit") == "DECO":
            continue
        item = {key: row.get(key) or "" for key in ("id", "module", "status", "dossier", "ref", "preteur", "created_at", "circuit")}
        item["created_at"] = str(item["created_at"])[:10]
        # Les écrans historiques ne savent ouvrir directement que ces trois types
        # (les demandes annulées sont exclues du suivi demandeur).
        item["detail"] = bool(item["id"] and item["module"] in PRODUCTION and
                              (role == "GESTIONNAIRE" or "annul" not in str(item["status"]).lower()))
        result.append(item)
    return result

def register_accueil(app, db_request):
    @app.get("/accueil")
    def esi_accueil():
        user = getattr(g, "esi_user", None) or {}
        role = user.get("profil")
        if role not in DESKTOP:
            abort(403)
        error = False
        try:
            tickets = recent_tickets(db_request, role, user.get("email"))
        except Exception:
            app.logger.exception("Accueil ESI: suivi des tickets indisponible")
            tickets, error = [], True
        response = make_response(render_template("esi_accueil.html", user=user, role=role,
                                                 tickets=tickets, error=error, limit=LIMIT))
        response.headers["Cache-Control"] = "private, no-store"
        return response
