"""Champs métier saisis sur les unités physiques d'une réception (pas les relations)."""
from reception_avis_common import numeric, text_field
from pymo_scope import clean

# Identité et relations (ESI, client, dossier, projet, Packing, statut) sont pilotées
# par le ticket et la répartition, jamais acceptées dans les données libres.
FIELDS = (
 ('reference','Référence article','text'), ('description','Désignation','text'),
 ('charge_projet','Chargé de projet','text'), ('transporteur_ref','Référence transporteur','text'),
 ('longueur_cm','Longueur article (cm)','number'), ('largeur_cm','Largeur article (cm)','number'),
 ('hauteur_cm','Hauteur article (cm)','number'), ('poids_kg','Poids article (kg)','number'),
 ('oeuvre_reference','Référence œuvre','text'), ('artiste','Artiste','text'),
 ('oeuvre_titre','Titre de l’œuvre','text'), ('oeuvre_technique','Technique','text'),
 ('oeuvre_inventaire','N° inventaire','text'), ('oeuvre_date','Date de l’œuvre','text'),
 ('oeuvre_longueur_cm','Longueur œuvre (cm)','number'), ('oeuvre_largeur_cm','Largeur œuvre (cm)','number'),
 ('oeuvre_hauteur_cm','Hauteur œuvre (cm)','number'), ('oeuvre_poids_kg','Poids œuvre (kg)','number'),
 ('statut_douanier','Statut douanier','text'), ('ima_numero','N° IMA','text'), ('ima_date','Date IMA','text'),
 ('preteur_nom','Prêteur','text'), ('preteur_ville','Ville du prêteur','text'), ('preteur_pays','Pays du prêteur','text'),
 ('oeuvre_dimensions_source','Dimensions source','text'), ('oeuvre_dimensions_cadre','Dimensions cadre','text'),
 ('source_emballage_reference','Référence emballage source','text'), ('source_emballage_type','Type emballage source','text'),
 ('source_emballage_longueur','Longueur emballage source','text'), ('source_emballage_largeur','Largeur emballage source','text'),
 ('source_emballage_hauteur','Hauteur emballage source','text'), ('source_enlevement','Enlèvement source','text'),
 ('source_livraison','Livraison source','text'),
)
DB_FIELDS={'reference','description','transporteur_ref','longueur_cm','largeur_cm','hauteur_cm','poids_kg'}
TYPES={k:t for k,_,t in FIELDS}

def initial_fields(article):
    return {k:clean(article.get(k)) for k,_,_ in FIELDS}

def validate_details(units, submitted):
    if not isinstance(submitted,dict): raise ValueError('Fiches articles invalides.')
    known={u['key']:u for u in units}
    if set(submitted)-set(known): raise ValueError('Une fiche ne correspond pas à une unité sélectionnée.')
    result={}
    for key, fields in submitted.items():
        if not isinstance(fields,dict) or set(fields)-set(TYPES): raise ValueError('Champ article non autorisé.')
        changes={}
        for field,value in fields.items():
            value=numeric(value) if TYPES[field]=='number' else text_field(value,500 if field=='description' else 250)
            if value!=known[key]['fields'].get(field,''):
                changes[field]=value
        if changes: result[key]=changes
    return result

def details_patch(current, raw, changes, metrics):
    """Réutilise le stockage de la Base Articles, conserve toutes les données brutes."""
    patch={k:v for k,v in changes.items() if k in DB_FIELDS}
    extra=dict(raw.get('article_fields') or {})
    extra.update({k:v for k,v in changes.items() if k not in DB_FIELDS})
    for prefix,target,source in (('',patch,current),('oeuvre_',extra,current)):
        keys=[prefix+k for k in ('longueur_cm','largeur_cm','hauteur_cm')]
        if any(k in changes for k in keys):
            vol,surf=metrics(*(target.get(k,source.get(k,'')) for k in keys))
            target[prefix+'volume_m3']=vol;target[prefix+'surface_m2']=surf
    raw['article_fields']=extra
    return patch

def bind_details(selected, details, display=None):
    """Les identifiants physiques sont ceux attribués par le moteur natif."""
    mapped={}
    for item in selected:
        per_esi={}
        for unit in item.get('reception_units') or []:
            key=f"{unit['index']}:{unit['unit_offset']}:{unit['part_index']}"
            esi=unit['esi_id']
            if key in (display or {}): per_esi[esi]=display[key]
            if key not in details: continue
            if esi in mapped: raise ValueError('Unité physique répétée.')
            mapped[esi]=details[key]
            if not display: per_esi[esi]=details[key]
        if per_esi: item['article_details_by_esi']=per_esi
    if len(mapped)!=len(details): raise ValueError('Impossible de retrouver une unité modifiée.')
    return mapped

def unit_display(item, esi):
    changes=(item.get('article_details_by_esi') or {}).get(esi,{})
    return dict(reference=changes.get('reference',item.get('reference')),
                designation=changes.get('description',item.get('designation') or item.get('description')),
                dimensions=changes.get('dimensions',item.get('dimensions')),
                charge_projet=changes.get('charge_projet'))

def display_snapshot(unit, changes):
    fields=dict(unit['fields'],**changes)
    return dict(reference=fields['reference'],description=fields['description'],
                charge_projet=fields['charge_projet'],dimensions=' x '.join(fields[k] for k in ('longueur_cm','largeur_cm','hauteur_cm') if fields[k]))

def validate_photos(units, files):
    from pathlib import Path
    known={u['key'] for u in units}
    result={}; total=0
    for name in files:
        if not name.startswith('photo:') or name[6:] not in known or len(files.getlist(name))!=1:
            raise ValueError('Photo non associée à une unité reçue.')
        fs=files[name]
        if not fs.filename: continue
        ext=Path(fs.filename).suffix.lower()
        content=fs.read(15*1024*1024+1)
        if not content or len(content)>15*1024*1024: raise ValueError('Photo vide ou supérieure à 15 Mo.')
        total+=len(content)
        if total>40*1024*1024: raise ValueError('40 Mo de photos maximum par réception.')
        mime={'.jpg':'image/jpeg','.jpeg':'image/jpeg','.png':'image/png','.webp':'image/webp'}.get(ext)
        valid=(mime=='image/jpeg' and content.startswith(b'\xff\xd8\xff') or
               mime=='image/png' and content.startswith(b'\x89PNG\r\n\x1a\n') or
               mime=='image/webp' and content[:4]==b'RIFF' and content[8:12]==b'WEBP')
        if not valid: raise ValueError('Photo invalide : JPG, PNG ou WEBP uniquement.')
        result[name[6:]]=(text_field(fs.filename,250),mime,content)
    return result
