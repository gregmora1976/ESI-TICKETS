"""Recherche commune des correspondances Articles (aucune fusion automatique)."""
from collections import defaultdict
from hashlib import sha256
import json
import unicodedata
from decimal import Decimal, InvalidOperation

IDENTIFIERS = ('reference', 'oeuvre_reference', 'oeuvre_inventaire')
WORK_DIMS=('oeuvre_longueur_cm', 'oeuvre_largeur_cm', 'oeuvre_hauteur_cm')
ARTICLE_DIMS=('longueur_cm', 'largeur_cm', 'hauteur_cm')
FIELDS=(*IDENTIFIERS,'artiste','oeuvre_titre',*WORK_DIMS,*ARTICLE_DIMS)
LABELS = {'reference': 'Référence article', 'oeuvre_reference': 'Référence œuvre',
          'oeuvre_inventaire': 'N° inventaire'}


def normal(value):
    s = str(value if value is not None else '').strip().casefold()
    s = ' '.join(''.join(c for c in unicodedata.normalize('NFKD', s)
                         if not unicodedata.combining(c)).split())
    if not any(c.isalnum() for c in s) or s in ('n/a', 'na', 'nc', 'n.c.', 'inconnu', 'sans objet', 'non renseigne', '0'):
        return ''
    return s


def identity_fields(article):
    result={k: normal(article.get(k)) for k in FIELDS}
    for k in (*WORK_DIMS,*ARTICLE_DIMS):
        if not result[k]: continue
        try:
            n=Decimal(result[k].replace(',', '.'))
            result[k]=str(n.normalize()) if n.is_finite() and n>0 else ''
        except InvalidOperation:
            result[k]=''
    return result


def physical_status(value):
    status = normal(value)
    if status == 'sorti':
        return 'sorti'
    if status in ('cree', 'attendu', 'a recevoir', 'prevu'):
        return 'attendu'
    return 'a_verifier'


def snapshot_token(rows, matches):
    # Confirmation liée aux champs, candidats et statuts réellement affichés.
    return sha256(json.dumps([rows, matches], ensure_ascii=False, sort_keys=True,
                             default=str).encode()).hexdigest()


class ArticleIndex:
    def __init__(self, articles, client):
        self.by_id = {}
        self.index = defaultdict(set)
        for a in articles:
            if (str(a.get('client') or '').strip().casefold() != str(client).strip().casefold()
                    or a.get('categorie_metier') != 'ARTICLE'
                    or 'annul' in normal(a.get('statut_logistique'))):
                continue
            eid = str(a.get('esi_id') or '').strip()
            if not eid:
                continue
            self.by_id[eid] = a
            self.index[('id',normal(eid))].add(eid)
            f = identity_fields(a)
            for k in IDENTIFIERS:
                if f[k]:
                    self.index[('id', f[k])].add(eid)
            if f['artiste'] and f['oeuvre_titre']:
                self.index[('title', f['artiste'], f['oeuvre_titre'])].add(eid)
            for group in (WORK_DIMS,ARTICLE_DIMS):
                dims=tuple(f[k] for k in group)
                if f['artiste'] and all(dims):
                    self.index[('dims',group,f['artiste'],*dims)].add(eid)

    def brief(self, eid, reasons, score, kind):
        a = self.by_id[eid]
        keys = ('esi_id', 'dossier', 'projet', 'reference', 'description',
                'oeuvre_reference', 'oeuvre_inventaire', 'artiste', 'oeuvre_titre',
                'longueur_cm', 'largeur_cm', 'hauteur_cm', 'poids_kg', 'statut_logistique', 'lieu_stockage')
        return dict({k: str(a[k]) if a.get(k) is not None else '' for k in keys},
                    reasons=reasons, score=score, kind=kind)

    def find(self, row, exclude=(), check_linked=False):
        f = identity_fields(row)
        excluded = set(exclude)
        linked = str(row.get('esi_id') or '')
        if linked: excluded.add(linked)
        excluded.discard('')
        ids = set()
        for k in IDENTIFIERS:
            if f[k]:
                ids.update(self.index[('id', f[k])])
        if f['artiste'] and f['oeuvre_titre']:
            ids.update(self.index[('title', f['artiste'], f['oeuvre_titre'])])
        for group in (WORK_DIMS,ARTICLE_DIMS):
            dims=tuple(f[k] for k in group)
            if f['artiste'] and all(dims):
                ids.update(self.index[('dims',group,f['artiste'],*dims)])
        results = []
        for eid in ids - excluded:
            a = self.by_id[eid]
            if str(a.get('parent_esi') or '') in excluded:
                continue
            af = identity_fields(a)
            reasons = []
            for k in IDENTIFIERS:
                if f[k] and f[k] == normal(eid):
                    reasons.append('N° ESI identique à la référence saisie')
                elif f[k] and f[k] in (af[j] for j in IDENTIFIERS):
                    reasons.append(LABELS[k] + ' identique')
            score = 100 if reasons else 0
            if f['artiste'] and f['artiste'] == af['artiste']:
                if f['oeuvre_titre'] and f['oeuvre_titre'] == af['oeuvre_titre']:
                    reasons.append('Artiste et titre identiques')
                    score = max(score, 60)
                for group, label in ((WORK_DIMS,'œuvre'),(ARTICLE_DIMS,'article')):
                    dims=tuple(f[k] for k in group)
                    if all(dims) and dims==tuple(af[k] for k in group):
                        reasons.append('Artiste et dimensions '+label+' identiques')
                        score=max(score,40)
            if reasons:
                results.append(self.brief(eid, reasons, score, 'correspondance'))
        if check_linked and linked in self.by_id and physical_status(self.by_id[linked].get('statut_logistique')) == 'a_verifier':
            results.append(self.brief(linked, ['Cet ESI est déjà enregistré avec un statut à vérifier avant réception'], 200, 'statut'))
        results.sort(key=lambda a: (-a['score'], a['esi_id']))
        return results

    def review(self, rows, exclude=(), check_linked=False):
        matches = {}
        for key, row in rows.items():
            found = self.find(row, exclude, check_linked)
            if found:
                matches[key] = found
        return dict(matches=matches, token=snapshot_token(rows, matches))


def load_index(client):
    """Une lecture paginée par contrôle, strictement limitée au client autorisé."""
    from agent_pymo import pages, q, ns
    # ILIKE sans joker : couvrir les variantes de casse, neutraliser les jokers.
    escaped = str(client).replace('\\', '\\\\').replace('%', '\\%').replace('_', '\\_').replace('*', '\\*')
    rows = pages('articles', 'select=*&client=ilike.' + q(escaped) + '&order=esi_id.asc')
    return ArticleIndex((ns()['_article_row_to_public'](r) for r in rows), client)


def require_review(review, acknowledged):
    if review['matches'] and acknowledged != review['token']:
        raise ValueError('Des correspondances existent dans la Base Articles. Vérifiez les alertes et confirmez votre choix avant de continuer.')
