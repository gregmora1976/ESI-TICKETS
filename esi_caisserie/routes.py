from flask import Blueprint, current_app, g, abort, render_template, jsonify, request, send_file, redirect
from pathlib import Path
from datetime import datetime, date
import json, io, csv, os, urllib.request, urllib.parse, urllib.error, re, ast, operator, math

APP_DIR = Path(__file__).resolve().parent

SUPABASE_URL = (os.getenv("ESI_CAISSERIE_SUPABASE_URL") or "").rstrip("/")
SUPABASE_KEY = os.getenv("ESI_CAISSERIE_SUPABASE_SERVICE_KEY") or ""

bp = Blueprint("esi_caisserie", __name__)

STATUTS = ["A créer", "En cours", "Caisse prête", "Annulée"]
DEFAULT_TYPES_CAISSE = ["PLEINE CP TYPE 15", "PLEINE CP TYPE 16", "PLEINE BOIS TYPE 15", "PLEINE BOIS TYPE 16"]
DEFAULT_PRICES = {
    "cp_m2": 45.0,
    "barres_ml": 4.0,
    "chevrons_ml": 6.0,
    "consommables": 15.0,
    "taux_horaire": 45.0,
    "heures": 2.0,
    "frais_generaux": 10.0,
    "marge": 20.0,
}

CAISSE_FIELDS = [
    "id", "statut", "numero_dossier", "numero_colis", "client", "reference",
    "destination", "charge_projet", "type_caisse", "longueur", "largeur",
    "hauteur", "poids_net", "delai_demande", "date_prevue", "nature_marchandises", "observations",
    "caissier", "atelier", "nom_scieur", "temps_scieur", "nom_barreur", "temps_barreur", "commentaire_atelier", "prix_achat",
    "prix_cession", "created_at", "updated_at"
]


def now_iso():
    return datetime.now().isoformat(timespec="seconds")


def today_iso():
    return date.today().isoformat()


def _as_text(value, default=""):
    if value is None:
        return default
    return str(value)


def num(v):
    try:
        return float(str(v).replace(",", "."))
    except Exception:
        return 0.0


def r1(v):
    return round(v, 1)


def supabase_rest_request(method, table, query="", payload=None, prefer=None):
    """Appel Supabase REST sans SDK, comme ESI Tickets."""
    if not SUPABASE_URL or not SUPABASE_KEY:
        raise RuntimeError("Configuration Render ESI_CAISSERIE_SUPABASE_URL / ESI_CAISSERIE_SUPABASE_SERVICE_KEY manquante")

    url = f"{SUPABASE_URL}/rest/v1/{table}"
    if query:
        url += "?" + query.lstrip("?")

    data = None
    headers = {
        "Authorization": f"Bearer {SUPABASE_KEY}",
        "apikey": SUPABASE_KEY,
        "Content-Type": "application/json",
    }

    if prefer:
        headers["Prefer"] = prefer
    elif method.upper() in ("POST", "PATCH", "DELETE"):
        headers["Prefer"] = "return=representation"

    if payload is not None:
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")

    req = urllib.request.Request(url, data=data, method=method.upper(), headers=headers)

    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            body = resp.read().decode("utf-8", errors="replace")
            if not body:
                return None
            return json.loads(body)
    except urllib.error.HTTPError as e:
        try:
            body = e.read().decode("utf-8", errors="replace")
        except Exception:
            body = ""
        current_app.logger.error("Caisserie Data API HTTP %s", e.code)
        raise RuntimeError(f"Erreur base caisserie HTTP {e.code}")
    except (urllib.error.URLError, TimeoutError, ValueError) as e:
        raise RuntimeError("Base caisserie indisponible") from e


def clean_caisse_row(caisse):
    row = {}

    numeric_fields = {
        "longueur",
        "largeur",
        "hauteur",
        "poids_net",
        "temps_scieur",
        "temps_barreur",
        "prix_achat",
        "prix_cession",
    }

    for key in CAISSE_FIELDS:
        if key not in caisse:
            continue

        value = caisse.get(key)

        # Valeurs vides => NULL dans PostgreSQL / Supabase
        if value is None or (isinstance(value, str) and not value.strip()):
            row[key] = None
            continue

        # Conversion explicite des colonnes numériques
        if key in numeric_fields:
            try:
                row[key] = float(str(value).replace(",", "."))
            except (ValueError, TypeError):
                row[key] = None
        else:
            row[key] = value

    return row


def normalize_caisse(row):
    c = {k: (row.get(k) if row.get(k) is not None else "") for k in CAISSE_FIELDS}
    c.setdefault("statut", "A créer")
    c.setdefault("atelier", "Secobois")
    return c


def list_caisses():
    rows = supabase_rest_request("GET", "caisses", "select=*&order=created_at.desc") or []
    return [normalize_caisse(r) for r in rows]


def get_prices():
    try:
        rows = supabase_rest_request("GET", "caisserie_settings", "select=value&key=eq.prices&limit=1") or []
        if rows:
            value = rows[0].get("value") or {}
            prices = DEFAULT_PRICES.copy()
            prices.update(value)
            return prices
    except Exception as e:
        raise RuntimeError("Tarifs caisserie indisponibles") from e
    return DEFAULT_PRICES.copy()


def save_prices(prices):
    current = DEFAULT_PRICES.copy()
    current.update({k: num(v) for k, v in prices.items()})
    supabase_rest_request(
        "POST", "caisserie_settings", "on_conflict=key",
        [{"key": "prices", "value": current}],
        prefer="resolution=merge-duplicates,return=minimal"
    )
    return current


def next_id(prefix="CAI"):
    rows = supabase_rest_request(
        "GET", "caisses",
        f"select=id&id=like.{urllib.parse.quote(prefix + '-*', safe='*-')}&order=id.desc&limit=5000"
    ) or []
    nums = []
    for row in rows:
        try:
            nums.append(int(str(row.get("id", "")).split("-")[1]))
        except Exception:
            pass
    return f"{prefix}-{(max(nums) if nums else 0) + 1:03d}"


def find_caisse(caisse_id):
    safe_id = urllib.parse.quote(caisse_id, safe="")
    rows = supabase_rest_request("GET", "caisses", f"select=*&id=eq.{safe_id}&limit=1") or []
    if not rows:
        return None
    return normalize_caisse(rows[0])


def insert_caisse(caisse):
    row = clean_caisse_row(caisse)
    result = supabase_rest_request(
        "POST", "caisses", "on_conflict=id", [row],
        prefer="resolution=merge-duplicates,return=representation"
    ) or []
    return normalize_caisse(result[0]) if result else caisse


def update_caisse(caisse_id, updates):
    safe_id = urllib.parse.quote(caisse_id, safe="")

    filtered = {
        k: v for k, v in updates.items()
        if k in CAISSE_FIELDS and k not in ["id", "created_at"]
    }
    cleaned = clean_caisse_row(filtered)
    cleaned["updated_at"] = now_iso()

    result = supabase_rest_request(
        "PATCH",
        "caisses",
        f"id=eq.{safe_id}",
        cleaned,
        prefer="return=representation",
    ) or []
    return normalize_caisse(result[0]) if result else find_caisse(caisse_id)


# ============================================================
# MODELES DE CAISSES PARAMETRABLES
# ============================================================

def slugify(value):
    value = (value or "").strip().upper()
    value = re.sub(r"[^A-Z0-9]+", "_", value)
    return value.strip("_") or f"TYPE_{int(datetime.now().timestamp())}"


def safe_eval_formula(expr, variables):
    """Évalue une formule simple : L, W, H, B4, C4... avec + - * / parenthèses."""
    expr = str(expr or "0").strip().replace(",", ".")
    if not expr:
        return 0.0

    allowed_names = {k: num(v) for k, v in variables.items()}
    allowed_ops = {
        ast.Add: operator.add,
        ast.Sub: operator.sub,
        ast.Mult: operator.mul,
        ast.Div: operator.truediv,
        ast.USub: operator.neg,
        ast.UAdd: operator.pos,
    }

    def _eval(node):
        if isinstance(node, ast.Expression):
            return _eval(node.body)
        if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
            return float(node.value)
        if isinstance(node, ast.Name):
            if node.id not in allowed_names:
                raise ValueError(f"Variable inconnue : {node.id}")
            return allowed_names[node.id]
        if isinstance(node, ast.BinOp):
            op = type(node.op)
            if op not in allowed_ops:
                raise ValueError("Opérateur non autorisé")
            return allowed_ops[op](_eval(node.left), _eval(node.right))
        if isinstance(node, ast.UnaryOp):
            op = type(node.op)
            if op not in allowed_ops:
                raise ValueError("Opérateur non autorisé")
            return allowed_ops[op](_eval(node.operand))
        raise ValueError("Formule non autorisée")

    tree = ast.parse(expr, mode="eval")
    return float(_eval(tree))


def get_type_names():
    try:
        rows = supabase_rest_request("GET", "caisse_types", "select=nom&actif=eq.true&order=nom.asc") or []
        names = [r.get("nom") for r in rows if r.get("nom")]
        return names or DEFAULT_TYPES_CAISSE
    except Exception as e:
        print("[MODELES] Liste types impossible :", e)
        return DEFAULT_TYPES_CAISSE


def get_caisse_type_by_name(type_name):
    safe_name = urllib.parse.quote(type_name or "", safe="")
    rows = supabase_rest_request("GET", "caisse_types", f"select=*&nom=eq.{safe_name}&limit=1") or []
    return rows[0] if rows else None


def get_caisse_type(type_id):
    safe_id = urllib.parse.quote(type_id or "", safe="")
    rows = supabase_rest_request("GET", "caisse_types", f"select=*&id=eq.{safe_id}&limit=1") or []
    return rows[0] if rows else None


def get_type_lines(type_id):
    safe_id = urllib.parse.quote(type_id or "", safe="")
    return supabase_rest_request("GET", "caisse_type_lignes", f"select=*&type_id=eq.{safe_id}&order=ordre.asc") or []


def compute_debit_from_model(caisse, model, lines):
    variables = model.get("variables") or {}
    variables.update({
        "L": num(caisse.get("longueur")),
        "W": num(caisse.get("largeur")),
        "H": num(caisse.get("hauteur")),
    })

    out_lines = []
    max_l, max_w, max_h = variables["L"], variables["W"], variables["H"]

    for line in lines:
        qte = safe_eval_formula(line.get("formule_quantite") or line.get("quantite") or "1", variables)
        longueur = safe_eval_formula(line.get("formule_longueur") or "0", variables)
        largeur = safe_eval_formula(line.get("formule_largeur") or "0", variables)
        epaisseur = safe_eval_formula(line.get("formule_epaisseur") or "0", variables)

        out_lines.append({
            "famille": line.get("famille") or "",
            "piece": line.get("piece") or "",
            "quantite": r1(qte),
            "longueur": r1(longueur),
            "largeur": r1(largeur),
            "epaisseur": r1(epaisseur),
        })

        # Estimation des dimensions extérieures : on prend les plus grandes pièces calculées.
        max_l = max(max_l, longueur)
        max_w = max(max_w, largeur)

    # Si des formules extérieures sont définies dans les variables, elles sont prioritaires.
    try:
        ext_l = safe_eval_formula(variables.get("EXT_L", ""), variables) if variables.get("EXT_L") else max_l
        ext_w = safe_eval_formula(variables.get("EXT_W", ""), variables) if variables.get("EXT_W") else max_w
        ext_h = safe_eval_formula(variables.get("EXT_H", ""), variables) if variables.get("EXT_H") else max_h
    except Exception:
        ext_l, ext_w, ext_h = max_l, max_w, max_h

    return {"ok": True, "dims_ext": {"longueur": r1(ext_l), "largeur": r1(ext_w), "hauteur": r1(ext_h)}, "lignes": out_lines}


def compute_debit(caisse):
    """Débit paramétrable depuis Supabase. Fallback sur le type 16 historique."""
    type_caisse = (caisse.get("type_caisse") or caisse.get("type_emballage") or "").strip()
    try:
        model = get_caisse_type_by_name(type_caisse)
        if model:
            lines = get_type_lines(model.get("id"))
            if lines:
                return compute_debit_from_model(caisse, model, lines)
    except RuntimeError:
        raise
    except Exception as e:
        print("[DEBIT MODELE] Erreur, fallback historique :", e)

    # Fallback historique PLEINE CP TYPE 16
    type_upper = type_caisse.upper()
    if type_upper not in ["PLEINE CP TYPE 16", "PLEIN CP TYPE 16"]:
        return {"ok": False, "message": "Débit automatique non paramétré pour ce type de caisse.", "dims_ext": {}, "lignes": []}

    L = num(caisse.get("longueur"))
    W = num(caisse.get("largeur"))
    H = num(caisse.get("hauteur"))
    B4, C4, D4, E4, C5, E5 = 10, 1.5, 4, 1.5, 1, 2.7

    dims_ext = {"longueur": r1(L + E4 + E4 + E5 + E5), "largeur": r1(W + E4 + E4 + E5 + E5), "hauteur": r1(H + E4 + E4 + E5 + B4)}
    cover_l = r1(L + E5 + E5 + C5 + C5)
    cover_w = r1(W + E5 + E5 + C5 + C5)
    cote_h = r1(H + C4 + D4)

    lignes = [
        {"famille": "CP", "piece": "PLATEAU", "quantite": 1, "longueur": L, "largeur": W, "epaisseur": C4},
        {"famille": "CP", "piece": "COUVERCLE", "quantite": 1, "longueur": cover_l, "largeur": cover_w, "epaisseur": C5},
        {"famille": "CP", "piece": "COTES", "quantite": 2, "longueur": cover_l, "largeur": cote_h, "epaisseur": C5},
        {"famille": "CP", "piece": "BOUTS", "quantite": 2, "longueur": W, "largeur": cote_h, "epaisseur": C5},
        {"famille": "BARRES", "piece": "SEMELLES", "quantite": 4, "longueur": cover_w, "largeur": 5, "epaisseur": B4},
        {"famille": "BARRES", "piece": "CHEMINS EXT", "quantite": 3, "longueur": L, "largeur": 6, "epaisseur": D4},
        {"famille": "BARRES", "piece": "BARRES L COUV", "quantite": 2, "longueur": cover_l, "largeur": B4, "epaisseur": E5},
        {"famille": "BARRES", "piece": "BARRES L COTES", "quantite": 4, "longueur": cover_l, "largeur": B4, "epaisseur": E5},
        {"famille": "BARRES", "piece": "BARRES L", "quantite": 4, "longueur": L, "largeur": B4, "epaisseur": E5},
        {"famille": "BARRES", "piece": "BARRES H", "quantite": 4, "longueur": r1(cote_h - 20), "largeur": B4, "epaisseur": E5},
    ]
    return {"ok": True, "dims_ext": dims_ext, "lignes": lignes}


def material_totals(caisse):
    debit = compute_debit(caisse)
    totals = {"cp_m2": 0.0, "barres_ml": 0.0, "chevrons_ml": 0.0, "autres": 0.0}
    for l in debit.get("lignes", []):
        famille = (l.get("famille") or "").upper()
        q = num(l.get("quantite"))
        lo = num(l.get("longueur"))
        la = num(l.get("largeur"))
        if famille == "CP":
            totals["cp_m2"] += q * lo * la / 10000
        elif famille == "BARRES":
            totals["barres_ml"] += q * lo / 100
        elif famille == "CHEVRONS":
            totals["chevrons_ml"] += q * lo / 100
        else:
            totals["autres"] += q
    return {k: round(v, 2) for k, v in totals.items()}


def quote(caisse, prices=None):
    prices = prices or get_prices()
    mat = material_totals(caisse)
    cp = mat["cp_m2"] * num(prices.get("cp_m2"))
    barres = mat["barres_ml"] * num(prices.get("barres_ml"))
    chevrons = mat["chevrons_ml"] * num(prices.get("chevrons_ml"))
    consommables = num(prices.get("consommables"))
    mo = num(prices.get("heures")) * num(prices.get("taux_horaire"))
    sous_total = cp + barres + chevrons + consommables + mo
    frais = sous_total * num(prices.get("frais_generaux")) / 100
    revient = sous_total + frais
    marge = revient * num(prices.get("marge")) / 100
    cession = revient + marge
    return {"matieres": mat, "prix_achat": round(revient, 2), "prix_cession": round(cession, 2), "detail": {"cp": round(cp, 2), "barres": round(barres, 2), "chevrons": round(chevrons, 2), "consommables": round(consommables, 2), "main_oeuvre": round(mo, 2), "frais": round(frais, 2), "marge": round(marge, 2)}}


@bp.route("/caisserie/devis")
def devis():
    return render_template("caisserie_module/devis.html", types=get_type_names() if caisserie_db_ready() else [])


@bp.route("/caisserie")
def caisserie():
    return render_template("caisserie_module/caisserie.html")


@bp.route("/caisserie/superviseur")
def superviseur():
    return render_template("caisserie_module/superviseur.html")


@bp.route("/caisserie/planning")
def planning():
    return render_template("caisserie_module/planning.html")


@bp.route("/caisserie/modeles-caisses")
def modeles_caisses():
    return render_template("caisserie_module/modeles_caisses.html")


@bp.route("/api/caisserie/caisses")
def api_list_caisses():
    return jsonify(list_caisses())


@bp.route("/api/caisserie/caisses/<caisse_id>", methods=["GET"])
def api_get_caisse(caisse_id):
    caisse = find_caisse(caisse_id)
    if not caisse:
        return jsonify({"error": "Caisse introuvable"}), 404
    return jsonify(caisse)


@bp.route("/api/caisserie/caisses/<caisse_id>", methods=["PUT"])
def api_update_caisse(caisse_id):
    if not find_caisse(caisse_id):
        return jsonify({"error": "Caisse introuvable"}), 404
    payload = request.get_json(silent=True) or {}
    allowed = {'nom_scieur','temps_scieur','nom_barreur','temps_barreur','date_prevue','commentaire_atelier'}
    if not isinstance(payload,dict) or not set(payload).issubset(allowed):
        return jsonify(error='Champs atelier invalides'), 400
    for k in ('temps_scieur','temps_barreur'):
        if k in payload and payload[k] not in ('',None):
            try:
                value = float(str(payload[k]).replace(',','.'))
                if not 0 <= value <= 10000: raise ValueError()
            except (ValueError,TypeError):
                return jsonify(error='Temps de fabrication invalide'), 400
    updated = update_caisse(caisse_id, payload)
    try:
        sync_linked(updated)
    except Exception:
        current_app.logger.exception('Synchronisation apres modification atelier impossible')
        return jsonify(error='Donnees atelier enregistrees, synchronisation ticket impossible. Actualiser Atelier.'), 503
    return jsonify({"ok": True, "caisse": updated})


def sync_linked(caisse):
    if not caisse or not str(caisse.get('id') or '').startswith('TICKET-'):
        return False
    debit = compute_debit(caisse) if caisse.get('statut') == 'Caisse prête' else None
    return current_app.extensions['esi_caisserie_sync_ticket'](caisse, debit)


@bp.route('/api/caisserie/reconcile', methods=['POST'])
def reconcile():
    changed = 0
    errors = []
    for caisse in list_caisses():
        if not str(caisse.get('id') or '').startswith('TICKET-'):
            continue
        try:
            changed += int(sync_linked(caisse))
        except Exception:
            current_app.logger.exception('Synchronisation ticket caisserie impossible')
            errors.append(caisse.get('id'))
    return jsonify(ok=not errors, updated=changed, errors=errors), (409 if errors else 200)


@bp.route("/api/caisserie/caisses/<caisse_id>/status", methods=["PATCH"])
def api_status(caisse_id):
    if not find_caisse(caisse_id):
        return jsonify({"error": "Caisse introuvable"}), 404
    statut = (request.get_json(silent=True) or {}).get("statut", "A créer")
    if statut not in STATUTS:
        return jsonify({"error": "Statut invalide"}), 400
    caisse = find_caisse(caisse_id)
    if statut == 'Caisse prête' and str(caisse_id).startswith('TICKET-'):
        if not compute_debit(caisse).get('ok') or min(num(caisse.get(k)) for k in ('longueur','largeur','hauteur')) <= 0:
            return jsonify(error='Dimensions ou debit invalides.'), 400
    updated = update_caisse(caisse_id, {"statut": statut})
    try:
        sync_linked(updated)
    except Exception:
        current_app.logger.exception('Statut atelier enregistre, synchronisation ticket impossible')
        return jsonify(error='Statut atelier enregistre, mais synchronisation ticket impossible. Reessayer ou actualiser Atelier.'), 503
    return jsonify({"ok": True, "caisse": updated})


@bp.route("/api/caisserie/caisses/<caisse_id>/debit")
def api_debit(caisse_id):
    caisse = find_caisse(caisse_id)
    if not caisse:
        return jsonify({"error": "Caisse introuvable"}), 404
    return jsonify(compute_debit(caisse))


@bp.route("/api/caisserie/devis", methods=["POST"])
def api_devis():
    payload = request.get_json(silent=True) or {}
    if not isinstance(payload, dict) or min(num(payload.get(k)) for k in ("longueur", "largeur", "hauteur")) <= 0:
        return jsonify(error="Renseigner les trois dimensions interieures."), 400
    if not compute_debit(payload).get("ok"):
        return jsonify(error="Debit non parametre pour ce modele."), 400
    return jsonify(quote(payload, get_prices()))


@bp.route("/api/caisserie/prices", methods=["GET", "POST"])
def api_prices():
    if request.method == "POST":
        payload = request.get_json(silent=True) or {}
        return jsonify(save_prices(payload))
    return jsonify(get_prices())


@bp.route("/api/caisserie/types-caisses", methods=["GET"])
def api_types_caisses():
    rows = supabase_rest_request("GET", "caisse_types", "select=*&order=nom.asc") or []
    return jsonify(rows)


@bp.route("/api/caisserie/types-caisses", methods=["POST"])
def api_create_type_caisse():
    payload = request.get_json(silent=True) or {}
    nom = payload.get("nom", "").strip()
    if not nom:
        return jsonify({"error": "Nom du type obligatoire"}), 400

    type_id = slugify(nom)
    variables = payload.get("variables") or {}
    lines = payload.get("lignes") or []

    model = {
        "id": type_id,
        "nom": nom,
        "variables": variables,
        "actif": True,
        "created_at": now_iso(),
        "updated_at": now_iso(),
    }
    supabase_rest_request("POST", "caisse_types", "on_conflict=id", [model], prefer="resolution=merge-duplicates,return=minimal")

    safe_id = urllib.parse.quote(type_id, safe="")
    supabase_rest_request("DELETE", "caisse_type_lignes", f"type_id=eq.{safe_id}", prefer="return=minimal")

    line_rows = []
    for i, line in enumerate(lines, 1):
        line_rows.append({
            "type_id": type_id,
            "ordre": i,
            "famille": line.get("famille", ""),
            "piece": line.get("piece", ""),
            "formule_quantite": str(line.get("formule_quantite", line.get("quantite", "1"))),
            "formule_longueur": str(line.get("formule_longueur", "")),
            "formule_largeur": str(line.get("formule_largeur", "")),
            "formule_epaisseur": str(line.get("formule_epaisseur", "")),
        })
    if line_rows:
        supabase_rest_request("POST", "caisse_type_lignes", "", line_rows, prefer="return=minimal")

    return jsonify({"ok": True, "id": type_id})


@bp.route("/api/caisserie/types-caisses/<type_id>", methods=["GET"])
def api_get_type_caisse(type_id):
    model = get_caisse_type(type_id)
    if not model:
        return jsonify({"error": "Type introuvable"}), 404
    model["lignes"] = get_type_lines(type_id)
    return jsonify(model)


@bp.route("/api/caisserie/types-caisses/<type_id>", methods=["PUT"])
def api_update_type_caisse(type_id):
    payload = request.get_json(silent=True) or {}
    model = get_caisse_type(type_id)
    if not model:
        return jsonify({"error": "Type introuvable"}), 404

    updates = {
        "nom": payload.get("nom", model.get("nom")),
        "variables": payload.get("variables", model.get("variables") or {}),
        "actif": bool(payload.get("actif", model.get("actif", True))),
        "updated_at": now_iso(),
    }
    safe_id = urllib.parse.quote(type_id, safe="")
    supabase_rest_request("PATCH", "caisse_types", f"id=eq.{safe_id}", updates, prefer="return=minimal")

    if "lignes" in payload:
        supabase_rest_request("DELETE", "caisse_type_lignes", f"type_id=eq.{safe_id}", prefer="return=minimal")
        rows = []
        for i, line in enumerate(payload.get("lignes") or [], 1):
            rows.append({
                "type_id": type_id,
                "ordre": i,
                "famille": line.get("famille", ""),
                "piece": line.get("piece", ""),
                "formule_quantite": str(line.get("formule_quantite", line.get("quantite", "1"))),
                "formule_longueur": str(line.get("formule_longueur", "")),
                "formule_largeur": str(line.get("formule_largeur", "")),
                "formule_epaisseur": str(line.get("formule_epaisseur", "")),
            })
        if rows:
            supabase_rest_request("POST", "caisse_type_lignes", "", rows, prefer="return=minimal")

    return jsonify({"ok": True})


@bp.route("/api/caisserie/types-caisses/<type_id>", methods=["DELETE"])
def api_delete_type_caisse(type_id):
    safe_id = urllib.parse.quote(type_id, safe="")
    supabase_rest_request("PATCH", "caisse_types", f"id=eq.{safe_id}", {"actif": False, "updated_at": now_iso()}, prefer="return=minimal")
    return jsonify({"ok": True})


@bp.route("/api/caisserie/types-caisses/<type_id>/test-debit", methods=["POST"])
def api_test_type_debit(type_id):
    model = get_caisse_type(type_id)
    if not model:
        return jsonify({"error": "Type introuvable"}), 404
    caisse = request.get_json(silent=True) or {}
    caisse["type_caisse"] = model.get("nom")
    return jsonify(compute_debit_from_model(caisse, model, get_type_lines(type_id)))


@bp.route("/api/caisserie/stats")
def api_stats():
    caisses = list_caisses()
    stats = {"total": len(caisses), "a_creer": 0, "en_cours": 0, "pretes": 0, "annulees": 0, "matieres": {"cp_m2": 0, "barres_ml": 0, "chevrons_ml": 0, "autres": 0}, "par_type": {}, "retards": 0}
    today = today_iso()

    for c in caisses:
        st = c.get("statut")
        if st == "A créer":
            stats["a_creer"] += 1
        if st == "En cours":
            stats["en_cours"] += 1
        if st == "Caisse prête":
            stats["pretes"] += 1
        if st == "Annulée":
            stats["annulees"] += 1

        type_label = c.get("type_caisse") or "Non renseigné"
        stats["par_type"][type_label] = stats["par_type"].get(type_label, 0) + 1

        if st == "Caisse prête":
            mt = material_totals(c)
            for k in stats["matieres"]:
                stats["matieres"][k] += mt[k]

        if c.get("delai_demande") and st not in ["Caisse prête", "Annulée"] and c.get("delai_demande") < today:
            stats["retards"] += 1

    stats["matieres"] = {k: round(v, 2) for k, v in stats["matieres"].items()}
    return jsonify(stats)


@bp.route("/api/caisserie/export/csv")
def api_export_csv():
    caisses = list_caisses()
    out = io.StringIO()
    writer = csv.writer(out, delimiter=";")
    writer.writerow(["ID", "Statut", "Dossier", "Colis", "Client", "Chargé projet", "Type", "Dimensions", "Délai", "Caissier", "Prix achat", "Prix cession"])
    for c in caisses:
        writer.writerow([c.get("id"), c.get("statut"), c.get("numero_dossier"), c.get("numero_colis"), c.get("client"), c.get("charge_projet"), c.get("type_caisse"), f"{c.get('longueur')} x {c.get('largeur')} x {c.get('hauteur')}", c.get("delai_demande"), c.get("caissier"), c.get("prix_achat"), c.get("prix_cession")])
    mem = io.BytesIO(out.getvalue().encode("utf-8-sig"))
    return send_file(mem, as_attachment=True, download_name="esi_caisserie.csv", mimetype="text/csv")



def caisserie_db_ready():
    try:
        parsed = urllib.parse.urlsplit(SUPABASE_URL)
        return bool(SUPABASE_KEY and parsed.scheme == 'https' and parsed.hostname and not (parsed.username or parsed.password or parsed.query or parsed.fragment))
    except ValueError:
        return False

@bp.context_processor
def module_context():
    return {'caisserie_db_ready': caisserie_db_ready()}

@bp.before_request
def protect_caisserie():
    if (getattr(g, 'esi_user', None) or {}).get('profil') not in ('ADMIN', 'CAISSERIE'):
        abort(403)
    if not caisserie_db_ready() and request.path.startswith('/api/caisserie/'):
        return jsonify(error='Configurer ESI_CAISSERIE_SUPABASE_URL et ESI_CAISSERIE_SUPABASE_SERVICE_KEY dans Render.'), 503

@bp.route('/api/caisserie/modeles-actifs')
def modeles_actifs():
    models = supabase_rest_request('GET','caisse_types','select=nom&actif=eq.true&order=nom.asc') or []
    names = [m.get('nom') for m in models if m.get('nom')]
    return jsonify(names or DEFAULT_TYPES_CAISSE)

@bp.errorhandler(RuntimeError)
def db_error(exc):
    current_app.logger.warning("Caisserie: echec d’une operation base de donnees")
    return jsonify(error="Base caisserie indisponible ou configuration incorrecte."), 503

@bp.route('/api/caisserie/transfer/<ticket_id>', methods=['POST'])
def transfer(ticket_id):
    if not re.fullmatch(r'[A-Za-z0-9_-]+', ticket_id):
        return jsonify(error='Identifiant invalide'), 400
    ticket = current_app.extensions['esi_caisserie_load_ticket'](ticket_id)
    if not ticket or ticket.get('module') != 'Fiche de caisse' or ticket.get('circuitCaisse') != 'DECO':
        return jsonify(error='Demande DECO introuvable'), 404
    cid = 'TICKET-' + ticket_id
    existing = find_caisse(cid)
    if existing:
        sync_linked(existing)
        return jsonify(ok=True, id=cid, existing=True)
    if ticket.get('status') in ('Terminé','Annulé','Annulée'):
        return jsonify(error='Cette demande est deja terminee ou annulee.'), 409
    dossier, ref = (str(ticket.get(k) or '').strip() for k in ('dossier','ref'))
    if dossier in ('','-') or ref in ('','-'):
        return jsonify(error='Attribuer le dossier et le numero Packing avant le transfert.'), 400
    dims = re.fullmatch(r'\s*(\d+(?:[.,]\d+)?)\s*[xX×]\s*(\d+(?:[.,]\d+)?)\s*[xX×]\s*(\d+(?:[.,]\d+)?)\s*(?:cm)?\s*', str(ticket.get('dimensions') or ''))
    if not dims or not all(math.isfinite(num(v)) and num(v)>0 for v in dims.groups()):
        return jsonify(error='Dimensions interieures invalides (L x l x h en cm).'), 400
    data = request.get_json(silent=True) or {}
    if not isinstance(data, dict): return jsonify(error='Modele invalide.'),400
    model = str(data.get('type_caisse') or ticket.get('typeCaisse') or '').strip()
    models = supabase_rest_request('GET','caisse_types','select=nom&actif=eq.true&order=nom.asc') or []
    names = [m.get('nom') for m in models if m.get('nom')]
    if model not in (names or DEFAULT_TYPES_CAISSE):
        return jsonify(error='Renseigner un type de caisse correspondant a un modele de fabrication.'), 400
    duplicate_query = 'select=id&numero_dossier=eq.' + urllib.parse.quote(dossier,safe='') + '&numero_colis=eq.' + urllib.parse.quote(ref,safe='') + '&limit=1'
    if supabase_rest_request('GET','caisses',duplicate_query):
        return jsonify(error='Ce dossier et ce numero existent deja en caisserie. Verifier la caisse historique avant transfert.'), 409
    def val(k):
        v = ticket.get(k)
        return None if v in (None, '', '-') else v
    for k in ('dateEmballage','dateFabrication'):
        if val(k):
            try: date.fromisoformat(str(val(k)))
            except ValueError: return jsonify(error='Date invalide dans le ticket.'), 400
    row = clean_caisse_row(dict(id=cid, statut='A créer', numero_dossier=dossier, numero_colis=ref, client=val('preteur'), reference=ticket_id, charge_projet=val('chargeProjet'), type_caisse=model, longueur=num(dims[1]), largeur=num(dims[2]), hauteur=num(dims[3]), delai_demande=val('dateEmballage'), date_prevue=val('dateFabrication'), observations=val('commentaire'), atelier='Secobois', created_at=now_iso(), updated_at=now_iso()))
    # Preserve the linked ticket and avoid overwriting a concurrent transfer.
    debit = compute_debit(row)
    if not debit.get('ok'):
        return jsonify(error='Aucune fiche de debit disponible pour ce modele. Configurer le modele avant le transfert.'), 400
    estimate = quote(row, get_prices())
    row.update(prix_achat=estimate['prix_achat'], prix_cession=estimate['prix_cession'])
    # The source ticket remains authoritative for the local packing number.
    supabase_rest_request('POST','caisses','on_conflict=id',[row],prefer='resolution=ignore-duplicates,return=minimal')
    sync_linked(find_caisse(cid) or row)
    return jsonify(ok=True,id=cid)
