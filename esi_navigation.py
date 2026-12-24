"""Navigation ESI commune, sans modification des règles ou données métier."""
from hashlib import sha256
from html import escape
import re
from urllib.parse import parse_qsl, urlencode, urlsplit

from flask import g, request, session

HOME = {"DEMANDEUR": "/demandeur", "OPERATEUR": "/operateur/accueil", "CAISSERIE": "/caisserie", "AGENT_PYMO": "/agent-pymo"}
LABELS = {"ADMIN": "Administrateur", "GESTIONNAIRE": "Gestionnaire",
          "DEMANDEUR": "Demandeur", "OPERATEUR": "Opérateur",
          "CAISSERIE": "Caisserie", "AGENT_PYMO": "Agent PYMO"}
# Seules des destinations HTML internes connues peuvent être proposées en retour.
COMMON = ("/accueil", "/demandeur", "/gestionnaire", "/gestion-reception", "/reception",
          "/articles", "/gestion-packing", "/mise-en-caisse", "/bon-sortie",
          "/operateur", "/aller-voir", "/catalogue-caisses",
          "/catalogue-methodologies", "/devis-caisses", "/constats",
          "/agent-pymo", "/caisserie", "/administrateur", "/admin",
          "/reporting", "/litiges", "/cleaner", "/packing/historique", "/changer-mot-de-passe")
QUERY_KEYS = {"ticket", "esi_id", "dossier", "source", "ref", "esi", "q",
              "page", "client", "target_esi", "titre", "nouveau", "caisse", "module"}


def home_for(role):
    # Les profils terrain conservent leur accueil dédié.
    return HOME.get(role, "/accueil")


def inside(path, prefix):
    return path == prefix or path.startswith(prefix + "/")


def permitted_page(path, role):
    if (path.endswith("/pdf") or path.startswith("/api/") or "/api/" in path
            or path.startswith("/static/") or "/assets/" in path
            or path.startswith("/devis-caisses/admin") and role != "ADMIN"):
        return False
    if role == "OPERATEUR":
        return any(inside(path, p) for p in ("/operateur", "/constats", "/packing/historique"))
    if role == "CAISSERIE":
        return inside(path, "/caisserie") or inside(path, "/constats/espace-client")
    if role == "AGENT_PYMO":
        return (inside(path, "/agent-pymo") or inside(path, "/constats")) and not inside(path, "/constats/espace-client")
    if role not in ("ADMIN", "GESTIONNAIRE", "DEMANDEUR"):
        return False
    if role != "ADMIN" and any(inside(path, p) for p in ("/administrateur", "/admin", "/reporting", "/litiges", "/cleaner", "/caisserie")):
        return False
    if role == "DEMANDEUR" and any(inside(path, p) for p in ("/accueil", "/gestionnaire", "/mise-en-caisse")):
        return False
    return any(inside(path, p) for p in COMMON)


def fallback_for(path, role):
    # Un retour direct fonctionne également après ouverture depuis un favori ou un QR.
    if inside(path, "/caisserie") and path != "/caisserie":
        return "/caisserie"
    if inside(path, "/agent-pymo") and path != "/agent-pymo":
        return "/agent-pymo"
    if inside(path, "/reporting") and path != "/reporting":
        return "/reporting"
    if inside(path, "/admin") or path.startswith("/administrateur/"):
        return "/administrateur"
    if path == "/reception" or path == "/articles":
        return "/gestion-reception"
    if path == "/aller-voir" and role in ("ADMIN", "GESTIONNAIRE"):
        return "/gestionnaire"
    if path == "/packing/historique":
        return "/operateur" if role == "OPERATEUR" else "/gestion-packing"
    if inside(path, "/constats") and path != "/constats":
        return "/constats/espace-client" if role == "CAISSERIE" else "/constats"
    return home_for(role)


def contextual_back(path, role, referrer, host):
    """Referrer same-host, HTML interne, jamais une URL libre ou un endpoint d'écriture."""
    if referrer and len(referrer) <= 8192:
        try:
            u = urlsplit(referrer)
            if (u.scheme in ("http", "https") and u.netloc.lower() == host.lower()
                    and u.path != path and u.path.startswith("/")
                    and not u.path.startswith("//") and "\\" not in u.path
                    and not any(ord(c) < 32 for c in u.path)
                    and permitted_page(u.path, role)):
                query = urlencode([(k, v) for k, v in parse_qsl(u.query, keep_blank_values=True)
                                   if k in QUERY_KEYS and len(v) <= 500])
                return u.path + ("?" + query if query else "")
        except (ValueError, UnicodeError):
            pass
    fallback = fallback_for(path, role)
    return fallback if fallback != path and permitted_page(fallback, role) else home_for(role)


def shell_html(role, path, csrf, referrer, host):
    home = home_for(role)
    back = contextual_back(path, role, referrer, host)
    # Identifiant opaque par session : pas de nom, mail ni jeton dans le stockage des filtres.
    context = sha256(csrf.encode("utf-8")).hexdigest()[:20]
    back_link = "" if path == home else (
        '<a class="esi-shell-back" href="' + escape(back, quote=True) + '">‹ Retour</a>')
    return (
        '<nav id="esi-shell" aria-label="Navigation ESI" data-context="' + context + '">'
        '<div class="esi-shell-links"><a class="esi-shell-home" href="' + escape(home, quote=True)
        + '" aria-label="Accueil ESI">⌂ Accueil</a>' + back_link + '</div>'
        '<span class="esi-shell-role">' + escape(LABELS[role]) + '</span>'
        '<form id="esi-shell-logout" method="post" action="/logout">'
        '<input type="hidden" name="csrf" value="' + escape(csrf, quote=True) + '">'
        '<button type="submit" class="esi-shell-exit">Déconnexion</button></form></nav>')


def inject_shell(body, nav, path):
    if 'id="esi-shell"' in body or not re.search(r"<html\b", body, re.I):
        return body
    body = re.sub(r"<html\b", '<html data-esi-shell="1" data-esi-page="' + escape(path, quote=True) + '"',
                  body, count=1, flags=re.I)
    assets = ('<link rel="stylesheet" href="/static/esi-shell.css?v=2">'
              '<script src="/static/esi-shell.js?v=2"></script>')
    head = re.search(r"</head\s*>", body, re.I)
    if head:
        body = body[:head.start()] + assets + body[head.start():]
    else:
        # Certaines pages d'administration historiques ont un head/body implicite.
        candidate = re.search(r"<body\b[^>]*>", body, re.I) or re.search(r"<div\b[^>]*>", body, re.I)
        if not candidate:
            return body
        body = body[:candidate.start()] + assets + body[candidate.start():]
    tag = re.search(r"<body\b[^>]*>", body, re.I)
    if tag:
        return body[:tag.end()] + nav + body[tag.end():]
    candidate = re.search(r"<div\b[^>]*>", body, re.I)
    if candidate:
        return body[:candidate.start()] + "<body>" + nav + body[candidate.start():]
    return body


# Screen styles are opt-in. Exclude the validated workspaces, public QR labels,
# downloads, HTML fragments and all API responses, even under a known prefix.
_SCREEN_GROUPS = {
    "account": ("/login", "/initialiser-admin", "/premiere-connexion",
                "/demander-acces", "/changer-mot-de-passe"),
    "home": ("/accueil", "/splash"),
    "history": ("/constats/import-historique", "/constats/corbeille"),
    "quality": ("/litiges",),
    "admin": ("/administrateur", "/administrateur/pymo-remplacement",
              "/admin/utilisateurs", "/admin/utilisateurs/importer", "/admin/journal"),
    "client": ("/client-pymo", "/client-pymo/articles", "/client-pymo/demandes",
               "/client-pymo/demandes/nouvelle"),
    "workshop": ("/caisserie", "/caisserie/demandes", "/caisserie/planning",
                 "/caisserie/devis", "/caisserie/superviseur", "/caisserie/modeles-caisses"),
    "report": ("/reporting", "/reporting/aller-voir", "/reporting/caisse",
               "/reporting/devis", "/reporting/utilisateurs", "/reporting/stockage",
               "/reporting/scans-caisses", "/reporting/qualite"),
    "tools": ("/catalogue-caisses", "/catalogue-methodologies", "/cleaner",
              "/aller-voir", "/mise-en-caisse", "/bon-sortie", "/reception"),
    "estimate": ("/devis-caisses", "/devis-caisses/index.html", "/devis-caisses/admin"),
    "scan": ("/operateur", "/packing/historique"),
    "agent": ("/agent-pymo/trello", "/agent-pymo/trello/demandes",
              "/agent-pymo/trello/demandes/nouvelles", "/agent-pymo/constats",
              "/agent-pymo/constats/reception", "/agent-pymo/constats/nouveau",
              "/agent-pymo/articles", "/agent-pymo/receptions"),
}
_SCREENS = {path: group for group, paths in _SCREEN_GROUPS.items() for path in paths}


def screen_group(path):
    path = path.rstrip("/")
    if re.fullmatch(r"/litiges/(?:mail/[a-f0-9]{64}|dossier/[0-9a-fA-F-]{36})", path):
        return "quality"
    if re.fullmatch(r"/client-pymo/(articles|demandes)/[^/]+", path):
        return "client"
    if re.fullmatch(r"/client-pymo/constats/[0-9a-fA-F-]{36}", path):
        return "client"
    if re.fullmatch(r"/agent-pymo/(action|avis)/[^/]+", path):
        return "agent"
    if re.fullmatch(r"/(article|pre-packing|colis)/[^/]+", path):
        return "scan"
    return _SCREENS.get(path)


def style_screen(body, group, user):
    # Les nouveaux gabarits Reporting reprennent directement la charte Demandeur.
    if group == "report" and 'data-esi-visual-pilot="reporting"' in body:
        return body
    if not group or 'data-esi-ui=' in body or not re.search(r'<html\b', body, re.I):
        return body
    if group == "scan" and not re.search(r'<main\b', body, re.I):
        return body
    body = re.sub(r'<html\b', '<html data-esi-ui="' + group + '"', body, count=1, flags=re.I)
    assets = '<link rel="stylesheet" media="screen" href="/static/esi-workspace.css?v=1">'
    # Some account screens have an implicit head and body.
    head = re.search(r'</head\s*>', body, re.I)
    end = head or re.search(r'</(?:body|html)\s*>', body, re.I)
    if not end:
        return body
    body = body[:end.start()] + assets + body[end.start():]
    if group not in ("client", "scan") and 'id="esi-shell"' in body:
        brand = ('<span class="esi-ui-brand"><img src="/static/logo.png" alt="ESI">'
                 '<strong>ESI TICKETS</strong></span>')
        body = body.replace('<div class="esi-shell-links">', brand + '<div class="esi-shell-links">', 1)
        name = " ".join(str(user.get(k) or "").strip() for k in ("prenom", "nom")).strip()
        if name:
            tag = '<span class="esi-shell-role">'
            body = body.replace(tag, tag + '<strong>' + escape(name) + '</strong>', 1)
    return body


def style_dialogs(body):
    """Include once on complete pages, including dialogs created after a click."""
    markers = ("<dialog", "modal-backdrop", 'class="modal"', "packing-inventory.js",
               "esi-chat-modal", "linkedArticleDetailModal", 'class="notice" id="notice"')
    if "/static/esi-dialogs.css" in body or not any(marker in body for marker in markers):
        return body
    head = re.search(r"</head\s*>", body, re.I)
    if not head:
        return body
    # Declare the dialog layer before the common workspace layer so the scoped
    # overrides take precedence over the historical !important rules.
    pos = body.find('<link rel="stylesheet" media="screen" href="/static/esi-workspace.css')
    if pos < 0 or pos > head.start():
        pos = head.start()
    link = '<link rel="stylesheet" href="/static/esi-dialogs.css?v=1" media="screen">'
    return body[:pos] + link + body[pos:]


def register_navigation(app):
    # Flask executes this after the shell has been inserted. The client and
    # scanner retain their independent navigation and role checks.
    @app.after_request
    def apply_workspace_style(response):
        if (response.status_code != 200 or response.mimetype != "text/html"
                or response.direct_passthrough or response.is_streamed
                or response.headers.get("Content-Disposition") or response.headers.get("Content-Encoding")):
            return response
        group = screen_group(request.path)
        if not group and b"<head" not in response.get_data():
            return response
        body = response.get_data(as_text=True)
        styled = style_screen(body, group, getattr(g, "esi_user", None) or {})
        styled = style_dialogs(styled)
        if styled != body:
            response.set_data(styled)
            response.headers.pop("ETag", None)
        return response

    @app.after_request
    def add_esi_shell(response):
        path = request.path
        user = getattr(g, "esi_user", None) or {}
        role = user.get("profil")
        csrf = session.get("esi_csrf", "")
        # Le diagnostic Trello est une lecture seule qui renvoie directement une
        # page HTML après POST. Conserver la barre même si Trello est indisponible.
        trello_result = (role == "ADMIN" and path == "/agent-pymo/trello"
                         and request.method == "POST" and response.status_code in (200, 503))
        # Les pages de connexion, QR publics, documents, aperçu client et scanner
        # ont une navigation spécifique. Ne pas injecter d'identité sur ces pages.
        if (role not in LABELS or not csrf or path in ("/operateur", "/operateur/accueil", "/qualite-terrain")
                or inside(path, "/client-pymo") or path.startswith(("/article/", "/pre-packing/", "/colis/"))
                or (request.method not in ("GET", "HEAD") and not trello_result)
                or (response.status_code not in (200, 403, 404) and not trello_result)
                or response.mimetype != "text/html"
                or (response.status_code in (200, 503) and (response.direct_passthrough or response.is_streamed))
                or response.headers.get("Content-Disposition") or response.headers.get("Content-Encoding")):
            return response
        # Ne modifier que les écrans métier internes. En cas de refus d'accès HTML,
        # rendre un retour utile sans dévoiler d'information métier.
        if response.status_code in (403, 404):
            if path.startswith(("/api/", "/static/")) or "/api/" in path:
                return response
            title = "Accès non autorisé" if response.status_code == 403 else "Page introuvable"
            body = ('<!doctype html><html lang="fr"><head><meta charset="utf-8">'
                    '<meta name="viewport" content="width=device-width,initial-scale=1">'
                    '<title>' + title + '</title></head><body><main class="esi-shell-error"><h1>'
                    + title + '</h1><p>Revenez à votre accueil ESI ou utilisez le bouton Retour.</p></main></body></html>')
        else:
            if not permitted_page(path, role):
                return response
            body = response.get_data(as_text=True)
        rendered = inject_shell(body, shell_html(role, path, csrf, request.referrer, request.host), path)
        if rendered != body or response.status_code in (403, 404):
            response.set_data(rendered)
            response.headers["Cache-Control"] = "private, no-store"
            response.headers.pop("ETag", None)
        return response
