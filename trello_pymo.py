"""Phase 1: diagnostic Trello PYMO explicitement en lecture seule.

Ce module ne possède aucune méthode d'écriture (ni Trello, ni Supabase).
Les identifiants restent côté serveur; les erreurs ne contiennent ni URL
privée, ni réponse brute, ni données d'authentification.
"""
from datetime import datetime
import json
import os
import re
import time
import unicodedata
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import HTTPRedirectHandler, Request, build_opener
from zoneinfo import ZoneInfo

API = 'https://api.trello.com/1'
REQUIRED = ('TRELLO_API_KEY', 'TRELLO_API_TOKEN', 'TRELLO_BOARD_ID')
ID = re.compile(r'^[0-9a-f]{24}$', re.I)
SHORT_ID = re.compile(r'^[A-Za-z0-9]{8}$')
CREDENTIAL = re.compile(r'^[A-Za-z0-9_-]+$')
MAX_BODY = 2 * 1024 * 1024
PREVIEW_LIMIT = 50
# Noms exacts normalisés du tableau existant, pas de correspondance floue.
ACTIVE = {
    'manutentions a faire': 'Manutention à qualifier',
    'manutentions en cours': 'Manutention à qualifier',
    'etiquettes a changer': 'Réétiquetage à qualifier',
    'depart enlevement client fournisseur dhl': 'Avis d’enlèvement (proposé)',
    'avis d arrivee': 'Avis d’arrivée (proposé)',
}
EXCLUDED = {
    'manutentions terminees': 'Historique exclu',
    'consignes generales': 'Consignes exclues',
}
REFERENCE_FULL = re.compile(r'(?<![A-Z0-9])(USA|DIV|SPF)[ _-]*(\d{1,8})(?!\d)', re.I)

class TrelloError(Exception):
    """Message volontairement sûr à présenter à l'administrateur."""

class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        # Ne jamais transmettre un en-tête d'autorisation à une autre URL.
        return None

def normalized(value):
    value = unicodedata.normalize('NFKD', str(value or '')).encode('ascii', 'ignore').decode()
    return ' '.join(re.findall(r'[a-z0-9]+', value.lower()))

def brief(value, limit):
    if not isinstance(value, str):
        return ''
    return value[:limit] + ('…' if len(value) > limit else '')

def configuration(environ=None):
    env = os.environ if environ is None else environ
    return {key: bool(str(env.get(key, '')).strip()) for key in (*REQUIRED, 'TRELLO_API_SECRET')}

def valid_id(value):
    return isinstance(value, str) and bool(ID.fullmatch(value))

def safe_board_id(value):
    return isinstance(value, str) and bool(ID.fullmatch(value) or SHORT_ID.fullmatch(value))

def rows(value):
    if not isinstance(value, list) or not all(isinstance(item, dict) for item in value):
        raise TrelloError('Réponse Trello inattendue. Réessayez ou vérifiez la configuration.')
    return value

class ReadOnlyTrello:
    def __init__(self, environ=None, opener=None):
        env = os.environ if environ is None else environ
        missing = [key for key, present in configuration(env).items() if key in REQUIRED and not present]
        if missing:
            raise TrelloError('Configuration Render incomplète : ' + ', '.join(missing) + '.')
        key, token = (str(env[name]).strip() for name in REQUIRED[:2])
        self.board_id = str(env['TRELLO_BOARD_ID']).strip()
        if not (CREDENTIAL.fullmatch(key) and CREDENTIAL.fullmatch(token)):
            raise TrelloError('Format des identifiants Trello invalide. Vérifiez les variables Render.')
        if not safe_board_id(self.board_id):
            raise TrelloError('TRELLO_BOARD_ID invalide : utilisez uniquement l’identifiant du tableau.')
        self._auth = f'OAuth oauth_consumer_key="{key}", oauth_token="{token}"'
        self._opener = opener or build_opener(NoRedirect())
        self._deadline = time.monotonic() + 16

    def _get(self, path, params=None):
        # Les seuls chemins proviennent des méthodes ci-dessous et d'identifiants validés.
        remaining = self._deadline - time.monotonic()
        if remaining <= 0:
            raise TrelloError('Délai de diagnostic dépassé. Relancez le test.')
        url = API + path + ('?' + urlencode(params) if params else '')
        req = Request(url, method='GET', headers={'Authorization': self._auth, 'Accept': 'application/json'})
        try:
            with self._opener.open(req, timeout=min(4, remaining)) as response:
                body = response.read(MAX_BODY + 1)
                if len(body) > MAX_BODY:
                    raise TrelloError('Réponse Trello trop volumineuse pour le diagnostic.')
                return json.loads(body)
        except HTTPError as exc:
            code = exc.code
            exc.close()
            messages = {
                401: 'Authentification Trello refusée : vérifiez la clé API et le token.',
                403: 'Accès Trello refusé : vérifiez les droits du compte sur PYMO.',
                404: 'Tableau ou colonne Trello introuvable : vérifiez la configuration.',
                429: 'Limite de requêtes Trello atteinte. Réessayez plus tard.',
            }
            raise TrelloError(messages.get(code, f'Trello a répondu avec une erreur HTTP {code}.')) from None
        except (URLError, TimeoutError, OSError):
            raise TrelloError('Trello est temporairement inaccessible depuis Render.') from None
        except (ValueError, UnicodeError):
            raise TrelloError('Réponse Trello illisible.') from None

    def preview(self):
        board = self._get('/boards/' + self.board_id, {'fields': 'name,closed,shortLink'})
        if (not isinstance(board, dict) or not valid_id(board.get('id'))
                or board.get('closed') is not False or normalized(board.get('name')) != 'pymo'):
            raise TrelloError('Le tableau configuré n’est pas le tableau PYMO ouvert attendu. Aucun contenu lu.')
        if self.board_id.lower() != board['id'].lower() and self.board_id != board.get('shortLink'):
            raise TrelloError('Identifiant du tableau incompatible. Aucun contenu lu.')
        bid = board['id']
        all_lists = rows(self._get('/boards/' + bid + '/lists', {'filter': 'open', 'fields': 'name,closed,idBoard'}))
        result = {'board': 'PYMO', 'lists': [], 'errors': 0, 'count': 0, 'unknown': 0, 'excluded': 0}
        known = set()
        for item in all_lists:
            if item.get('closed') is not False or item.get('idBoard') != bid or not valid_id(item.get('id')):
                continue
            name = brief(item.get('name'), 160)
            n = normalized(name)
            info = {'name': name, 'kind': ACTIVE.get(n) or EXCLUDED.get(n) or 'Colonne non reconnue — ignorée',
                    'cards': [], 'count': 0, 'error': '', 'mode': 'active' if n in ACTIVE else 'excluded' if n in EXCLUDED else 'unknown'}
            result['lists'].append(info)
            if info['mode'] != 'active':
                result['excluded' if n in EXCLUDED else 'unknown'] += 1
                continue
            if n in known:
                info['error'] = 'Nom de colonne en double : contenu non lu.'
                result['errors'] += 1
                continue
            known.add(n)
            try:
                cards = rows(self._get('/lists/' + item['id'] + '/cards'))
                # Une carte déplacée entre les deux requêtes ou hors de PYMO est écartée.
                safe = [card for card in cards if card.get('closed') is False
                        and card.get('idBoard') == bid and card.get('idList') == item['id'] and valid_id(card.get('id'))]
                info['count'] = len(safe)
                result['count'] += len(safe)
                info['cards'] = [project_card(card) for card in safe[:PREVIEW_LIMIT]]
            except TrelloError as exc:
                info['error'] = str(exc)
                result['errors'] += 1
        result['missing'] = [name for name in ACTIVE if name not in known]
        return result

def due_label(value):
    if not isinstance(value, str) or not value:
        return ''
    try:
        d = datetime.fromisoformat(value.replace('Z', '+00:00'))
        return d.astimezone(ZoneInfo('Europe/Paris')).strftime('%d/%m/%Y %H:%M') if d.tzinfo else ''
    except (ValueError, OverflowError):
        return ''

def project_card(card):
    title = brief(card.get('name'), 240)
    desc = brief(card.get('desc'), 400)
    refs = list(dict.fromkeys(f'{p.upper()}_{number}' for p, number in REFERENCE_FULL.findall(title + '\n' + desc)))
    badges = card.get('badges') if isinstance(card.get('badges'), dict) else {}
    attachments = badges.get('attachments', 0)
    short = card.get('shortLink')
    labels = card.get('labels')
    labels = [brief(x.get('name'), 80) or brief(x.get('color'), 25) for x in labels[:12] if isinstance(x, dict)] if isinstance(labels, list) else []
    return {'title': title or '(Sans titre)', 'description': desc, 'references': refs[:15],
            'date': due_label(card.get('due')), 'attachments': attachments if type(attachments) is int and attachments >= 0 else 0,
            'labels': [label for label in labels if label],
            'url': 'https://trello.com/c/' + short if isinstance(short, str) and SHORT_ID.fullmatch(short) else ''}
