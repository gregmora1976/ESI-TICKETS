"""Dedicated operator landing page; existing scan/label routes remain unchanged."""
import secrets
from urllib.parse import urlsplit

from flask import abort, g, render_template, session

HOME = "/operateur/accueil"


def operator_next_path(next_path):
    """Preserve direct links already allowed by ESI security, including signed QR."""
    parsed = urlsplit(next_path)
    if parsed.scheme or parsed.netloc or not parsed.path.startswith("/") or parsed.path.startswith("//"):
        return HOME
    path = parsed.path
    if path in (HOME, "/operateur", "/constats", "/qualite-terrain", "/packing/historique"):
        return next_path
    if path.startswith(("/article/", "/pre-packing/", "/colis/", "/constats/")):
        return next_path
    return HOME


def register_operator_home(app):
    @app.get(HOME)
    def operator_home():
        user = getattr(g, "esi_user", None) or {}
        if user.get("profil") not in ("OPERATEUR", "ADMIN") or not user.get("id"):
            abort(403)
        if not session.get("esi_csrf"):
            session["esi_csrf"] = secrets.token_urlsafe(32)
        return render_template("operateur_accueil.html", user=user, csrf=session["esi_csrf"]), 200, {"Cache-Control": "private, no-store"}
