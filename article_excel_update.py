"""Shared non-destructive Excel article import helpers."""
from datetime import datetime
from urllib.parse import quote
import re, unicodedata, math

def norm(v):
    s=unicodedata.normalize('NFKD',str(v or '').replace('œ','oe').replace('Œ','OE'))
    return re.sub(r'[^a-z0-9]+',' ',''.join(c for c in s if not unicodedata.combining(c)).lower()).strip()

ALIASES={
 'esi_id':'n esi|numero esi|esi id|id esi', 'reference':'reference|ref|ref item|reference article|ref article|n inventaire|numero inventaire|reference esi|reference pinto',
 'description':'designation|description|titre|description de la marchandise', 'dossier':'dossier|n dossier|numero dossier|ref dossier', 'client':'client|nom client|nom du client', 'projet':'projet|expo|projet expo|projet ou expo|reference projet|titre expo', 'lieu_stockage':'stockage|lieu stockage|lieu de stockage', 'charge_projet':'charge|charge projet|charge de projet', 'quantite':'quantite|qte|qty', 'serial':'numero prepacking|numero pre packing|n pre packing|n prepacking|n de serie|numero de serie', 'type_colis':'type pre packing|type prepacking|type colis', 'artiste':'artiste|nom artiste|nom de l artiste', 'oeuvre_reference':'reference oeuvre|ref oeuvre|n ref oeuvre|oeuvre reference', 'oeuvre_titre':'titre oeuvre|titre de l oeuvre|oeuvre titre', 'oeuvre_technique':'technique|technique oeuvre|technique de l oeuvre|oeuvre technique', 'statut_douanier':'statut douanier|douane', 'ima_numero':'n ima|no ima|numero ima|ima numero', 'ima_date':'date ima|ima date', 'ref_caisse':'ref packing|reference packing|ref caisse', 'dernier_colis':'dernier colis', 'statut_logistique':'statut logistique', 'transporteur_ref':'transporteur ref|reference transporteur'}
for field,label,short,unit in [('longueur_cm','longueur','L','cm'),('largeur_cm','largeur','l','cm'),('hauteur_cm','hauteur','H','cm'),('poids_kg','poids','poids','kg'),('volume_m3','volume','volume','m3'),('surface_m2','surface','surface','m2')]:
    ALIASES[field]=f'{label}|{label} {unit}|{label} pre packing|{label} prepacking|{label} pre packing {unit}'
    ALIASES['oeuvre_'+field]=f'oeuvre {label} {unit}|oeuvre {label}|{label} oeuvre {unit}|{label} oeuvre'
ALIASES['poids_kg']+='|poids brut kg'; ALIASES['surface_m2']+='|surface au sol'
MAP={a:k for k,v in ALIASES.items() for a in v.split('|')}

def refkey(v):
    return ' '.join(str(v or '').strip().casefold().split())

def headers(row):
    found={}; ignored=[]
    for i,v in enumerate(row):
        if v is None or not str(v).strip(): continue
        s=str(v).strip(); key={'L':'longueur_cm','l':'largeur_cm','H':'hauteur_cm','h':'hauteur_cm'}.get(s) or MAP.get(norm(s))
        if not key: ignored.append(s); continue
        if key in found: raise ValueError('Colonnes en double : '+s)
        found[key]=i
    return found,ignored

DB={'reference','description','dossier','client','projet','lieu_stockage','statut_logistique','transporteur_ref','longueur_cm','largeur_cm','hauteur_cm','poids_kg','volume_m3','surface_m2'}
EXTRA={'charge_projet','artiste','oeuvre_reference','oeuvre_titre','oeuvre_technique','statut_douanier','ima_numero','ima_date'}|{'oeuvre_'+k for k in ('longueur_cm','largeur_cm','hauteur_cm','poids_kg','volume_m3','surface_m2')}
def changes(row, values, public, metrics, actor='', text=str):
    old=public(row); raw=dict(row.get('raw_json') or {}); extra=dict(raw.get('article_fields') or {}); patch={}; events=[]
    for k,v in values.items():
        if k not in DB|EXTRA or v is None or not str(v).strip(): continue
        if k.endswith(('_cm','_kg','_m3','_m2')):
            try:
                x=float(str(v).replace(',','.')); assert math.isfinite(x) and x>=0
            except (ValueError,AssertionError): raise ValueError('Valeur numerique invalide : '+k)
            v=str(x).removesuffix('.0')
            try:
                if float(str(old.get(k)).replace(',','.'))==x: continue
            except (ValueError,TypeError): pass
        if str(old.get(k) or '').strip()==str(v).strip(): continue
        (patch if k in DB else extra)[k]=v
        events.append(dict(date=datetime.now().isoformat(),field=k,old=str(old.get(k) or ''),new=str(v),actor=actor,source='Import Excel'))
    for prefix in ('','oeuvre_'):
        dims=[prefix+k for k in ('longueur_cm','largeur_cm','hauteur_cm')]
        if any(e['field'] in dims for e in events):
            target=extra if prefix else patch
            v,s=metrics(*(target.get(k,old.get(k)) for k in dims)); target[prefix+'volume_m3']=v; target[prefix+'surface_m2']=s
    if events:
        raw['article_fields']=extra; raw['article_change_history']=list(raw.get('article_change_history') or [])+events; patch['raw_json']=raw
    return patch,events

PYMO_COLUMNS = {
    'reference pymo': ('reference pymo', 'projet', 'projet expo'),
    'nouvelle reference pymo': ('nouvelle reference pymo', 'nouveau projet'),
    'reference esi': ('reference esi', 'n esi', 'numero esi'),
    'n de serie': ('n de serie', 'numero de serie', 'reference'),
    'designation': ('designation', 'description', 'titre'),
    'date sortie': ('date sortie', 'date de sortie'),
}

def pymo_headers(row):
    raw={norm(v):i for i,v in enumerate(row) if v is not None}
    return {k:next(raw[a] for a in aliases if a in raw)
            for k,aliases in PYMO_COLUMNS.items() if any(a in raw for a in aliases)}

def pymo_layout(row):
    h=pymo_headers(row)
    return {'reference pymo','nouvelle reference pymo','reference esi','designation'} <= set(h)

def pymo_update(ws, commit, db, public, search, metrics, dossier, actor, text):
    """Legacy inventory: update projects only; never treat old identifiers as ESI IDs."""
    if not dossier: raise ValueError('Inventaire PYMO : renseigner le dossier ESI-TICKETS actuel')
    it=ws.iter_rows(); first=[c.value for c in next(it,())]; h=pymo_headers(first)
    stats=dict(articles_a_creer=0,articles_a_mettre_a_jour=0,articles_inchanges=0,articles_crees=0,articles_mis_a_jour=0,errors=[],details=[],colonnes_reconnues=['reference pymo (projet origine)','nouvelle reference pymo (projet prioritaire)','reference esi (historique)','n de serie','designation','date sortie'],colonnes_ignorees=[str(v) for i,v in enumerate(first) if v is not None and i not in h.values()])
    rows=[]; offset=0
    while True:
        part=db('GET','articles','select=*&dossier=eq.'+quote(dossier,safe='')+'&order=article_no.asc&limit=200&offset='+str(offset)) or []
        rows.extend(part)
        if len(part)<200: break
        offset+=len(part)
    rows=[r for r in rows if public(r)['categorie_metier']=='ARTICLE' and norm(r.get('client'))=='pymo']
    plans={}; conflicts=set()
    def red(c):
        for color in (getattr(getattr(c,'font',None),'color',None),getattr(getattr(c,'fill',None),'fgColor',None)):
            if color is not None and color.type=='rgb' and str(color.rgb)[-6:].upper()=='FF0000': return True
        return False
    for n,r in enumerate(it,2):
        def val(k):
            i=h.get(k,-1); return text(r[i].value) if 0<=i<len(r) and r[i].value is not None else ''
        legacy=val('reference esi'); serial=val('n de serie'); desc=val('designation'); project=val('nouvelle reference pymo') or val('reference pymo')
        if not any((legacy,serial,desc,project)): continue
        if val('date sortie') or any(red(c) for c in r if c.value is not None): continue
        if not project: continue
        try:
            if not desc or not (legacy or serial): raise ValueError('Identification historique insuffisante')
            def matches(a):
                raw=a.get('raw_json') or {}; old=refkey(raw.get('reference_esi_origine')); ref=refkey(a.get('reference'))
                return (bool(legacy) and refkey(legacy) in (old,ref)) or (bool(serial) and refkey(serial)==ref)
            candidates=[a for a in rows if matches(a)]
            verified=[a for a in candidates if norm(a.get('description'))==norm(desc)]
            if len(candidates)!=1 or len(verified)!=1: raise ValueError('Correspondance historique absente ou ambigue : '+legacy+' / '+serial+' / '+desc)
            a=verified[0]; aid=a['esi_id']
            if norm(a.get('statut_logistique'))=='sorti': raise ValueError('Article sorti')
            if aid in plans:
                conflicts.add(aid); raise ValueError('Article repete dans le fichier : '+aid)
            patch,events=changes(a,{'projet':project},public,metrics,actor)
            plans[aid]=(n,a,patch,events)
        except Exception as e: stats['errors'].append(dict(ligne=n,error=str(e)))
    for aid,(n,a,patch,events) in plans.items():
        if aid in conflicts:
            stats['errors'].append(dict(ligne=n,error='Article repete : aucune modification')); continue
        stats['articles_a_mettre_a_jour' if events else 'articles_inchanges']+=1
        if events:
            stats['details'].append(dict(ligne=n,esi_id=aid,changes=events))
            if commit:
                try:
                    patch['updated_at']=datetime.now().isoformat(); patch['search_text']=search(dict(a,**patch))
                    if not db('PATCH','articles','esi_id=eq.'+quote(aid,safe=''),patch,prefer='return=representation'): raise ValueError('Modification non confirmee')
                    stats['articles_mis_a_jour']+=1
                except Exception as e: stats['errors'].append(dict(ligne=n,error=str(e)))
    return stats

IMPORT_VERSION = "PYMO-20261211-R4"

def run(content, commit, db, public, create, search, metrics, identity, default_dossier, actor, text, date, force_pymo=False):
    from io import BytesIO
    from openpyxl import load_workbook
    wb=load_workbook(BytesIO(content),read_only=True,data_only=True)
    stats=dict(articles_a_creer=0,articles_a_mettre_a_jour=0,articles_inchanges=0,articles_crees=0,articles_mis_a_jour=0,errors=[],details=[])
    cache={}; plans=[]; seen=set()
    def lookup(query): return db('GET','articles',query) or []
    try:
        it=wb.active.iter_rows(values_only=True); first=next(it,())
        if force_pymo or pymo_layout(first):
            if not pymo_layout(first): raise ValueError("Format PYMO non reconnu : " + repr([norm(v) for v in first if v is not None]))
            result = pymo_update(wb.active,commit,db,public,search,metrics,default_dossier,actor,text)
            return dict(result, import_version=IMPORT_VERSION, import_mode="pymo")
        if any("pymo" in norm(v) for v in first): raise ValueError("Inventaire PYMO detecte mais colonnes requises manquantes : " + repr([norm(v) for v in first if v is not None]))
        h,ignored=headers(first)
        stats.update(colonnes_reconnues=list(h),colonnes_ignorees=ignored)
        if not set(h)&{'reference','esi_id','description'}: raise ValueError('Reference, N ESI ou designation requis')
        for n,r in enumerate(it,2):
            values={k:text(r[i]) for k,i in h.items() if i<len(r) and r[i] is not None}; values={k:v for k,v in values.items() if v!=''}
            if not values: continue
            try:
                if any(values.get(k) for k in ('serial','ref_caisse','dernier_colis','type_colis')): raise ValueError('Relations : utiliser le mode Articles + Pre-packing ou la fiche Article')
                d=values.get('dossier') or default_dossier; eid=values.get('esi_id',''); ref=values.get('reference',''); a=None
                if eid:
                    eid=re.sub(r'^ESI[- ]?','',eid,flags=re.I); matches=lookup('select=*&esi_id=eq.'+quote('ESI-'+eid,safe='')+'&limit=2')
                    if len(matches)!=1 or public(matches[0])['categorie_metier']!='ARTICLE': raise ValueError('N ESI introuvable ou non Article')
                    a=matches[0]
                    # Le dossier de la fenetre ne s'applique pas aux articles identifies.
                    existing_dossier=text(a.get('dossier'))
                    if values.get('dossier') and values['dossier']!=existing_dossier:
                        raise ValueError('Changement de dossier non autorise par import')
                    d=existing_dossier
                    values.pop('dossier',None)
                    if values.get('client') and norm(values['client'])!=norm(a.get('client')): raise ValueError('Client incompatible avec N ESI')
                if not d and not a: raise ValueError('Dossier requis')
                if not a and d not in cache:
                    rows=[]; offset=0
                    while True:
                        part=lookup('select=*&dossier=eq.'+quote(d,safe='')+'&order=article_no.asc&limit=200&offset='+str(offset)); rows+=part
                        if len(part)<200: break
                        offset+=len(part)
                    cache[d]=(rows,identity(d))
                rows,ident=cache[d] if not a else ([],{})
                client=values.get('client') or (a or {}).get('client') or ident.get('client','')
                if not a and ref:
                    candidates=[r for r in rows if public(r)['categorie_metier']=='ARTICLE' and refkey(r.get('reference'))==refkey(ref) and norm(r.get('client'))==norm(client)]
                    if len(candidates)>1: raise ValueError('Reference ambigue : fournir le N ESI')
                    if not candidates and any(public(r)['categorie_metier']=='ARTICLE' and refkey(r.get('reference'))==refkey(ref) for r in rows): raise ValueError('Reference existante avec client different')
                    a=candidates[0] if candidates else None
                qty=int(values.get('quantite','1'))
                if qty!=1: raise ValueError('Quantite ambigue ou invalide')
                key=('id',a['esi_id']) if a else ('ref',d,norm(client),refkey(ref)) if ref else ('row',n)
                if key in seen: raise ValueError('Reference repetee dans le fichier')
                seen.add(key)
                if 'ima_date' in values: values['ima_date']=date(values['ima_date'])
                if a:
                    patch,events=changes(a,values,public,metrics,actor)
                    stats['articles_a_mettre_a_jour' if events else 'articles_inchanges']+=1
                    if events: plans.append((n,a,patch,1)); stats['details'].append(dict(ligne=n,esi_id=a['esi_id'],changes=events))
                else:
                    if not ref: raise ValueError('Reference unique requise pour une nouvelle fiche ; utiliser N ESI pour une fiche existante')
                    now=datetime.now().isoformat(); base=dict(ticket_id=None,source_module='Import Excel',source_index=n,unit_index=1,type_objet='PRODUIT',dossier=d,client=client,projet='',reference=ref,description='',ref_caisse='',dernier_colis='',transporteur_ref='',lieu_stockage='',statut_logistique='Créé',created_at=now,updated_at=now,raw_json={'source':'import_excel','article_fields':{'charge_projet':ident.get('charge_projet','')}})
                    patch,_=changes(base,values,public,metrics,actor); base.update(patch); plans.append((n,None,base,qty)); stats['articles_a_creer']+=qty
            except Exception as e: stats['errors'].append(dict(ligne=n,error=str(e)))
    finally: wb.close()
    if commit:
        for n,a,p,qty in plans:
            try:
                p['updated_at']=datetime.now().isoformat(); p['search_text']=search(dict(a or {},**p))
                if a:
                    if not db('PATCH','articles','esi_id=eq.'+quote(a['esi_id'],safe=''),p,prefer='return=representation'): raise ValueError('Modification non confirmee')
                    stats['articles_mis_a_jour']+=1
                else:
                    for i in range(qty): create(dict(p,unit_index=i+1)); stats['articles_crees']+=1
            except Exception as e: stats['errors'].append(dict(ligne=n,error=str(e)))
    return stats
