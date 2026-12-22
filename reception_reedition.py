"""Prépare un bon de réception réédité sans modifier son historique.

La référence, la composition, le stockage à réception et la date d'origine
restent ceux du bon initial. Les champs descriptifs sont actualisés par N° ESI.
"""
from copy import deepcopy


def text(value):
    return '' if value is None else str(value).strip()


def find_reception(ticket, reference):
    module = text(ticket.get('module')).replace('’', "'")
    if module == "Avis d'arrivée" or text(ticket.get('id')).startswith('ARR-'):
        kind = 'avis'
        entries = list(ticket.get('receptionsAvisArrivee') or [])
        if not entries:
            last = ticket.get('receptionAvisArrivee')
            if isinstance(last, dict):
                entries = [last]
        cancelled = ticket.get('receptionsAvisArriveeAnnulees') or []
    elif module in ("Demande d'enlèvement", "Demande d'enlevement") or text(ticket.get('id')).startswith('ENL-'):
        kind = 'enlevement'
        enl = ticket.get('enlevement') or {}
        entries = enl.get('bons_livraison') or []
        cancelled = enl.get('bons_livraison_annules') or []
    else:
        raise ValueError('Ce ticket ne possède pas de bons de réception.')
    if text(ticket.get('status')).casefold() in ('annulé', 'annule'):
        raise ValueError('Ticket annulé : réédition impossible.')
    if any(isinstance(r, dict) and text(r.get('reference')) == reference for r in cancelled):
        raise ValueError('Réception annulée : réédition impossible.')
    matches = [r for r in entries if isinstance(r, dict) and text(r.get('reference')) == reference]
    if len(matches) != 1 or matches[0].get('annulee'):
        raise ValueError('Bon de réception actif introuvable ou ambigu.')
    return kind, deepcopy(matches[0])


def esi_ids(item):
    values = item.get('esi_ids') or []
    if not isinstance(values, list):
        return []
    return [text(v) for v in values if text(v)]


def _legacy_qty(item):
    try:
        return max(1, int(float(text(item.get('quantite') or 1).replace(',', '.'))))
    except (ValueError, TypeError, OverflowError):
        return 1


def prepare_bon(bon, load_rows, public):
    result = deepcopy(bon)
    source = result.get('items') or []
    if not isinstance(source, list) or not source or not all(isinstance(item, dict) for item in source):
        raise ValueError('Aucune ligne de réception exploitable dans ce bon.')
    ids = list(dict.fromkeys(i for row in source for i in esi_ids(row)))
    if not ids:
        raise ValueError('Ce bon historique ne contient pas de N° ESI : actualisation fiable impossible.')
    rows = load_rows(ids)
    updated = 0
    missing = []
    legacy_count = 0
    output = []
    for item in source:
        units = esi_ids(item)
        if not units:
            # Le générateur PDF d'origine traite ces lignes en quantités historiques.
            output.append(item)
            legacy_count += _legacy_qty(item)
            continue
        for esi in units:
            # Une ligne distincte par unité physique : deux ESI d'une même ligne
            # peuvent maintenant avoir des références différentes.
            line = deepcopy(item)
            line['esi_ids'] = [esi]
            # Les quantités du bon seront toujours calculées par ESI dans le PDF.
            row = rows.get(esi)
            article = public(row) if row else None
            if not article or text(article.get('categorie_metier')).upper() != 'ARTICLE':
                missing.append(esi)
                output.append(line)
                continue
            # Réédition : les données actuelles priment sur le snapshot initial.
            line.pop('article_details_by_esi',None)
            for dest, key in (('reference', 'reference'), ('designation', 'description'), ('projet', 'projet')):
                if key in article and article[key] is not None:
                    line[dest] = text(article[key])
            # Les dimensions propres à l'article, jamais celles du Pre-Packing.
            # Si l'article ne porte aucune dimension, conserver la mesure historique.
            dimensions = [text(article.get(k)) for k in ('longueur_cm', 'largeur_cm', 'hauteur_cm')]
            if any(v and v != '-' for v in dimensions):
                line['dimensions'] = ' x '.join(v if v and v != '-' else '-' for v in dimensions)
            updated += 1
            output.append(line)
    if updated == 0:
        raise ValueError('Aucun Article du bon ne peut être retrouvé dans la base Articles.')
    result['items'] = output
    result['lignes_historiques'] = len(missing) + legacy_count
    return result, {'articles_actualises': updated, 'esi_introuvables': list(dict.fromkeys(missing)),
                    'lignes_sans_esi': legacy_count, 'lignes_historiques': result['lignes_historiques']}
