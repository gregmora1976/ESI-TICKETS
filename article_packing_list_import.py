"""Import de la trame COLISAGE : ARTICLES uniquement, sans lien logistique.

Les valeurs complémentaires sont stockées dans raw_json.article_fields, comme les
champs métier existants. L'analyse n'écrit ni en base ni dans Storage.
"""
from collections import Counter
from datetime import date, datetime
from hashlib import sha256
from io import BytesIO
from pathlib import PurePosixPath
from urllib.parse import quote
from zipfile import ZipFile, BadZipFile
import json
import posixpath
import re
import unicodedata
import xml.etree.ElementTree as ET

from openpyxl import load_workbook
from PIL import Image

IMPORT_VERSION = 'PACKING-LIST-ARTICLES-R1'
MAX_FILE = 60 * 1024 * 1024
MAX_UNPACKED = 250 * 1024 * 1024
MAX_IMAGE = 15 * 1024 * 1024
MAX_BATCH = 8
MAX_ROWS = 3000
# Exact 19-column format: L and l are deliberately distinct.
COLUMNS = ('N°', "Type d'emballage", 'L', 'l', 'h', 'Pays', 'Ville', 'Prêteur',
           "Numéro d'œuvre", 'Visuel', 'Auteur/Artiste', 'Titre français', 'Date',
           'N° Inventaire', 'Dimensions oeuvre H x L x P en cm',
           'Dimensions avec cadre H x L x P en cm', 'Matière / technique', 'Enlèvement', 'Livraison')
FIELDS = ('source_emballage_reference', 'source_emballage_type', 'source_emballage_longueur',
          'source_emballage_largeur', 'source_emballage_hauteur', 'preteur_pays', 'preteur_ville',
          'preteur_nom', 'oeuvre_reference', None, 'artiste', 'oeuvre_titre', 'oeuvre_date',
          'oeuvre_inventaire', 'oeuvre_dimensions_source', 'oeuvre_dimensions_cadre',
          'oeuvre_technique', 'source_enlevement', 'source_livraison')


def value(v):
    if v is None:
        return ''
    if isinstance(v, datetime):
        return v.date().isoformat() if v.time() == datetime.min.time() else v.isoformat()
    if isinstance(v, date):
        return v.isoformat()
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    return str(v).strip()


def norm(v):
    v = value(v).casefold().replace('œ', 'oe').replace('’', "'")
    v = ''.join(c for c in unicodedata.normalize('NFKD', v) if not unicodedata.combining(c))
    return re.sub(r'\s+', ' ', re.sub(r'[^a-z0-9]+', ' ', v)).strip()


def inventory(v):
    return '' if norm(v) in ('', 'sans inventaire', 'non renseigne', 'neant', 'n a') else value(v)


def local(el):
    return el.tag.rsplit('}', 1)[-1]


def children(root, name):
    return [e for e in root if local(e) == name]


def descendants(root, name):
    return [e for e in root.iter() if local(e) == name]


def relation_id(el):
    return next((v for k, v in el.attrib.items() if k.endswith('}id')), '')


def xml(z, path):
    data = z.read(path)
    if b'<!DOCTYPE' in data.upper() or b'<!ENTITY' in data.upper():
        raise ValueError('XML non pris en charge')
    return ET.fromstring(data)


def target_path(base, target):
    path = posixpath.normpath(target.lstrip('/') if target.startswith('/') else posixpath.join(base, target))
    if not path.startswith('xl/') or '..' in PurePosixPath(path).parts:
        raise ValueError('Chemin Excel invalide')
    return path


def relationships(z, path):
    return {e.get('Id'): e.get('Target') for e in xml(z, path)
            if e.get('TargetMode', '').lower() != 'external' and e.get('Target')}


def sheet_path(z, sheet_name):
    book = xml(z, 'xl/workbook.xml')
    rels = relationships(z, 'xl/_rels/workbook.xml.rels')
    for sheet in descendants(book, 'sheet'):
        if sheet.get('name') == sheet_name:
            return target_path('xl', rels[relation_id(sheet)])
    raise ValueError('Feuille COLISAGE introuvable')


def rich_image_paths(z, path):
    """Resolve cell vm -> valueMetadata -> rich value -> image relationship.

    Never assume media filenames or sequential image order match article rows.
    """
    sheet = xml(z, path)
    vm_cells = [c for c in descendants(sheet, 'c') if c.get('vm') and re.fullmatch(r'J\d+', c.get('r', ''))]
    if not vm_cells:
        return {}, {}
    result, errors = {}, {}
    try:
        meta = xml(z, 'xl/metadata.xml')
        types = children(meta, 'metadataTypes')[0]
        type_names = [e.get('name') for e in types]
        future = next(e for e in children(meta, 'futureMetadata') if e.get('name') == 'XLRICHVALUE')
        value_meta = children(meta, 'valueMetadata')[0]
        rv = xml(z, 'xl/richData/rdrichvalue.xml')
        structures = xml(z, 'xl/richData/rdrichvaluestructure.xml')
        rel_order = xml(z, 'xl/richData/richValueRel.xml')
        rel_targets = relationships(z, 'xl/richData/_rels/richValueRel.xml.rels')
    except (KeyError, IndexError, StopIteration, ET.ParseError) as exc:
        return {}, {int(c.get('r')[1:]): 'Métadonnées visuelles non reconnues' for c in vm_cells}
    for cell in vm_cells:
        row = int(cell.get('r')[1:])
        try:
            i = int(cell.get('vm')) - 1
            if i < 0: raise ValueError('vm')
            record = next(e for e in children(value_meta[i], 'rc') if type_names[int(e.get('t')) - 1] == 'XLRICHVALUE')
            idx = int(record.get('v'))
            rich_idx = int(descendants(future[idx], 'rvb')[0].get('i'))
            obj = rv[rich_idx]
            struct = structures[int(obj.get('s'))]
            if struct.get('t') != '_localImage': raise ValueError('image non locale')
            rel_slot = next(i for i, key in enumerate(struct) if key.get('n') == '_rvRel:LocalImageIdentifier')
            rel_idx = int(obj[rel_slot].text)
            rid = relation_id(rel_order[rel_idx])
            dest = target_path('xl/richData', rel_targets[rid])
            if not dest.startswith('xl/media/') or dest not in z.namelist(): raise ValueError('image absente')
            result[row] = dest
        except (IndexError, KeyError, TypeError, ValueError, StopIteration):
            errors[row] = 'Visuel intégré illisible ou non local'
    return result, errors


def validated_image(raw):
    if not raw or len(raw) > MAX_IMAGE:
        raise ValueError('Visuel vide ou supérieur à 15 Mo')
    try:
        with Image.open(BytesIO(raw)) as im:
            fmt = im.format
            if im.width * im.height > 64_000_000: raise ValueError('Visuel trop grand')
            im.verify()
    except Exception as exc:
        raise ValueError('Visuel non valide') from exc
    formats = {'PNG': ('png', 'image/png'), 'JPEG': ('jpg', 'image/jpeg'), 'WEBP': ('webp', 'image/webp')}
    if fmt not in formats: raise ValueError('Format de visuel non pris en charge (PNG, JPEG, WEBP)')
    ext, mime = formats[fmt]
    return {'data': raw, 'ext': ext, 'mime': mime, 'sha': sha256(raw).hexdigest()}


def precise_dims(s):
    """Parse only an unambiguous three-values H x L x P expression in cm.
    Never reorder data with inconsistent labels, unknown thickness, or qualifiers.
    """
    s = value(s)
    n = r'(\d+(?:[.,]\d+)?)'
    m = re.fullmatch(rf'\s*{n}\s*[x×]\s*{n}\s*[x×]\s*{n}\s*(?:cm)?\s*', s, re.I)
    if not m: return ('', '', '')
    h, l, p = (v.replace(',', '.') for v in m.groups())
    return l, p, h


def source_key(fields):
    # Require exact source identity, not merely a repeated number of work.
    # Inventory differentiates the 16 separate works bearing number 134.
    parts = [norm(fields.get('preteur_nom')), norm(inventory(fields.get('oeuvre_inventaire'))),
             norm(fields.get('oeuvre_reference')), norm(fields.get('oeuvre_titre')), norm(fields.get('artiste'))]
    return sha256(json.dumps(parts, ensure_ascii=False).encode()).hexdigest()


def parse(content):
    if not content or len(content) > MAX_FILE:
        raise ValueError('Fichier vide ou supérieur à 60 Mo')
    try:
        with ZipFile(BytesIO(content)) as z:
            infos = z.infolist()
            if len(infos) > 20000 or sum(i.file_size for i in infos) > MAX_UNPACKED:
                raise ValueError('Classeur trop volumineux une fois décompressé')
            if len(set(z.namelist())) != len(infos): raise ValueError('Classeur ZIP avec entrées dupliquées')
            book = load_workbook(BytesIO(content), data_only=True, read_only=True, keep_links=False)
            try:
                names = [name for name in book.sheetnames if norm(name) == 'colisage']
                if len(names) != 1: raise ValueError('La feuille COLISAGE est requise pour cette trame')
                ws = book[names[0]]
                reader = ws.iter_rows(min_row=1, max_col=19, values_only=True)
                top = next(reader, ()); second = next(reader, ()); header = next(reader, ())
                if len(header) != 19 or any((value(a) != b if i in (2,3,4) else norm(a) != norm(b)) for i,(a,b) in enumerate(zip(header,COLUMNS))):
                    raise ValueError('Trame COLISAGE non reconnue : les 19 colonnes A à S doivent correspondre au modèle analysé')
                metadata = dict(dossier=value(top[15]), client=value(top[0]), projet=value(top[2]),
                                expediteur=value(second[0]), destinataire=value(second[10]), feuille=ws.title)
                paths, photo_errors = rich_image_paths(z, sheet_path(z, ws.title))
                # Traditional floating images are also accepted, only when anchored to J.
                floating = {}; floating_conflicts = set()
                if any(p.startswith('xl/drawings/drawing') and p.endswith('.xml') for p in z.namelist()):
                    wb2 = load_workbook(BytesIO(content), data_only=True, keep_links=False)
                    try:
                        for im in wb2[ws.title]._images:
                            anchor = getattr(im.anchor, '_from', None)
                            if anchor is None or anchor.col != 9: continue
                            row = anchor.row + 1
                            if row in floating or row in paths: floating_conflicts.add(row); continue
                            try: floating[row] = validated_image(im._data())
                            except ValueError as exc: photo_errors[row] = str(exc)
                    finally: wb2.close()
                rows = []; cache = {}; errors = []
                for row_no, cells in enumerate(reader, 4):
                    if not any(value(cells[i]) for i in (8,10,11,13)): continue
                    if len(rows) >= MAX_ROWS: raise ValueError('Plus de 3000 articles : scinder le fichier')
                    fields = {k: value(v) for k,v in zip(FIELDS,cells) if k}
                    photo = None; warning = ''
                    if row_no in floating_conflicts: warning = 'Plusieurs visuels pour cette cellule : vérifier avant import'
                    elif row_no in paths:
                        path = paths[row_no]
                        try:
                            if path not in cache: cache[path] = validated_image(z.read(path))
                            photo = cache[path]
                        except ValueError as exc: warning = str(exc)
                    elif row_no in floating: photo = floating[row_no]
                    elif row_no in photo_errors: warning = photo_errors[row_no]
                    elif value(cells[9]): warning = 'Visuel non récupérable (aucune image locale liée)'
                    # No photo in the workbook is not a fabricated photo. A broken image is blocked.
                    fields['source_emballage_reference'] = value(cells[0])
                    rows.append(dict(ligne=row_no, fields=fields, photo=photo, photo_error=warning, key=source_key(fields)))
                if not rows: raise ValueError('Aucune ligne article trouvée')
                return metadata, rows
            finally: book.close()
    except (BadZipFile, KeyError, ET.ParseError) as exc:
        raise ValueError('Classeur Excel invalide ou incomplet') from exc


def existing_rows(db, dossier, public):
    rows = []; offset = 0
    while True:
        batch = db('GET', 'articles', 'select=*&dossier=eq.' + quote(dossier, safe='') + '&order=article_no.asc&limit=200&offset=' + str(offset)) or []
        rows.extend(public(r) for r in batch)
        if len(batch) < 200: break
        offset += len(batch)
    return [r for r in rows if r.get('categorie_metier') == 'ARTICLE']


def source_of(row):
    raw = row.get('raw_json') if isinstance(row.get('raw_json'), dict) else {}
    return raw.get('packing_list_import') if isinstance(raw.get('packing_list_import'), dict) else {}


def potential_match(row, fields):
    inv = norm(inventory(fields.get('oeuvre_inventaire')))
    old_inv = norm(inventory(row.get('oeuvre_inventaire')))
    ref = norm(fields.get('oeuvre_reference'))
    old_ref = norm(row.get('oeuvre_reference'))
    other = norm(row.get('reference'))
    lender = norm(fields.get('preteur_nom')); old_lender = norm(row.get('preteur_nom'))
    if lender and old_lender and lender != old_lender: return False
    if inv and old_inv and inv != old_inv: return False
    if inv and inv in (old_inv,other): return True
    if ref and ref in (old_ref,other):
        # Shared number is permitted when distinct inventory or source identity proves separation.
        title = norm(fields.get('oeuvre_titre')); old_title = norm(row.get('oeuvre_titre') or row.get('description'))
        artist = norm(fields.get('artiste')); old_artist = norm(row.get('artiste'))
        return not ((title and old_title and title != old_title) or (artist and old_artist and artist != old_artist))
    # Existing unreferenced article with the same artist/title/lender is ambiguous.
    return bool(lender and old_lender and lender == old_lender and norm(fields.get('oeuvre_titre')) and
                norm(fields.get('oeuvre_titre')) == norm(row.get('oeuvre_titre') or row.get('description')) and
                norm(fields.get('artiste')) == norm(row.get('artiste')))


def run(content, commit, db, public, create, search, metrics, identity, upload, filename, dossier='', actor='', selected=None, fingerprint=''):
    meta, rows = parse(content)
    if dossier and meta['dossier'] and dossier != meta['dossier']:
        raise ValueError('Dossier saisi différent du dossier présent dans le fichier')
    dossier = dossier or meta['dossier']
    if not dossier: raise ValueError('N° de dossier obligatoire')
    meta['dossier'] = dossier
    known = identity(dossier) or {}
    if known.get('client') and meta['client'] and norm(known['client']) != norm(meta['client']):
        raise ValueError('Le client du fichier diffère du client déjà enregistré pour ce dossier. Vérifier le fichier.')
    meta['client'] = known.get('client') or meta['client']
    meta['projet'] = meta['projet'] or known.get('projet') or ''
    meta['charge_projet'] = known.get('charge_projet') or ''
    file_hash = sha256(content).hexdigest()
    token = sha256((file_hash+'|'+dossier).encode()).hexdigest()
    if commit and (fingerprint != token or not selected or len(selected) > MAX_BATCH or len(set(selected)) != len(selected)):
        raise ValueError('Analyse préalable et lot de lignes valide requis')
    if commit and not set(selected) <= {r['ligne'] for r in rows}: raise ValueError('Lignes inconnues')
    counts = Counter(r['key'] for r in rows)
    existing = existing_rows(db, dossier, public)
    stats = dict(import_version=IMPORT_VERSION, fingerprint=token, dossier=dossier, client=meta['client'], projet=meta['projet'],
        lignes_total=len(rows), visuels_recuperables=sum(bool(r['photo']) for r in rows),
        fichiers_images_distincts=len({r['photo']['sha'] for r in rows if r['photo']}), articles_a_creer=0,
        articles_crees=0, articles_inchanges=0, visuels_importes=0, erreurs=[], details=[], lignes_valides=[])
    for r in rows:
        if commit and r['ligne'] not in selected: continue
        f = r['fields']; p = r['photo']; key = r['key']; no = r['ligne']
        title = f['oeuvre_titre']; status=''; note=''; esi=''
        same = [a for a in existing if source_of(a).get('source_key') == key]
        if not title: status, note = 'a_verifier', 'Titre absent'
        elif r['photo_error']: status, note = 'a_verifier', r['photo_error']
        elif counts[key] > 1: status, note = 'a_verifier', 'Identité répétée dans le fichier'
        elif len(same) == 1: status, note, esi = 'existant', 'Article déjà importé, aucune modification', same[0].get('esi_id','')
        elif len(same) > 1: status, note = 'a_verifier', 'Plusieurs articles ESI correspondent à cette identité'
        else:
            # Matching a legacy article is deliberately not an automatic update.
            # Imported records with distinct inventory may share oeuvre_reference.
            matches = [a for a in existing if potential_match(a, f)]
            if matches: status, note = 'a_verifier', 'Correspondance possible : ' + ', '.join(str(a.get('esi_id','')) for a in matches[:10])
            else: status = 'a_creer'
        if status == 'a_creer':
            stats['articles_a_creer'] += 1; stats['lignes_valides'].append(no)
            if commit:
                now = datetime.now().isoformat()
                l,w,h = precise_dims(f['oeuvre_dimensions_source']); volume,surface = metrics(l,w,h)
                extra = dict(f, categorie_metier='ARTICLE', charge_projet=meta['charge_projet'],
                             oeuvre_longueur_cm=l, oeuvre_largeur_cm=w, oeuvre_hauteur_cm=h,
                             oeuvre_volume_m3=volume, oeuvre_surface_m2=surface)
                raw = {'source':'packing_list_import','article_fields':extra,'packing_list_import':{
                    'source_key':key,'file_sha256':file_hash,'filename':filename,'sheet':meta['feuille'],
                    'row':no,'actor':actor,'date':now,'expediteur':meta['expediteur'],'destinataire':meta['destinataire'],
                    'original_fields':dict(f)}}
                payload = dict(ticket_id=None,source_module='Import packing list',source_index=None,unit_index=1,
                    type_objet='PRODUIT', reference=inventory(f['oeuvre_inventaire']) or f['oeuvre_reference'],
                    description=title,dossier=dossier,client=meta['client'],projet=meta['projet'],ref_caisse='',
                    transporteur_ref='',longueur_cm='',largeur_cm='',hauteur_cm='',volume_m3='',surface_m2='',
                    poids_kg='',lieu_stockage='',statut_logistique='Créé',created_at=now,updated_at=now,raw_json=raw)
                try:
                    if p:
                        # Unique to the article identity and bytes; retries are idempotent.
                        storage = 'article_photos/packing_list/'+sha256((dossier+'|'+key).encode()).hexdigest()+'/'+p['sha']+'.'+p['ext']
                        upload(storage,p['data'],p['mime'])
                        raw.update(photo_storage_path=storage,photo_filename='visuel.'+p['ext'],photo_content_type=p['mime'],photo_updated_at=now)
                    payload['search_text'] = search(payload)
                    a = create(payload)
                    esi = a.get('esi_id',''); status='cree'; stats['articles_crees']+=1
                    if p: stats['visuels_importes']+=1
                    existing.append(public(a))
                except Exception as exc:
                    # No automatic delete or overwrite: a reusable storage object can remain after a DB failure.
                    status, note = 'a_verifier', 'Échec de création ou de sauvegarde du visuel : '+str(exc)
        elif status == 'existant': stats['articles_inchanges'] += 1
        if status == 'a_verifier': stats['erreurs'].append({'ligne':no,'error':note})
        stats['details'].append(dict(ligne=no, reference=f['oeuvre_reference'], inventaire=f['oeuvre_inventaire'],
            titre=title, preteur=f['preteur_nom'], visuel=bool(p), statut=status, note=note, esi_id=esi))
    return stats
