"""Read-only inventory replacement planning. No database writes."""
from collections import defaultdict
from datetime import date, datetime
from io import BytesIO
import math
from openpyxl import load_workbook


def text(v):
    if v is None: return ''
    if isinstance(v, float) and v.is_integer(): return str(int(v))
    return str(v).strip()


def plan(content):
    wb = load_workbook(BytesIO(content), read_only=True, data_only=True)
    groups = defaultdict(list); issues = []; reserved = []
    try:
        if 'SUIVI PYMO' not in wb.sheetnames: raise ValueError('Onglet SUIVI PYMO obligatoire')
        ws = wb['SUIVI PYMO']; ws.reset_dimensions(); rows = ws.values
        headers = [text(x).casefold() for x in next(rows)]
        required = ['numero pre packing','n° de série','désignation','référence pymo','nouvelle référence pymo','longueur','largeur','hauteur','poids','date sortie','date transfert','date de réception','quantité']
        if any(k not in headers for k in required): raise ValueError('Colonnes manquantes : '+', '.join(k for k in required if k not in headers))
        for n,r in enumerate(rows,2):
            def v(k):
                i=headers.index(k); return r[i] if i<len(r) else None
            ref=text(v('numero pre packing')); desc=text(v('désignation')); serial=text(v('n° de série'))
            if not ref:
                if desc or serial: issues.append((n,'','N° Pre-packing absent'))
                continue
            if not desc and not serial and not text(v('référence pymo')) and not text(v('nouvelle référence pymo')):
                reserved.append(ref); continue
            measures=[]
            for k in ('longueur','largeur','hauteur','poids'):
                val=v(k); x=None
                if text(val):
                    try:
                        x=float(text(val).replace(',','.'))
                        if not math.isfinite(x) or x<=0: raise ValueError()
                    except ValueError:
                        x=None; issues.append((n,ref,'Mesure invalide : '+k))
                measures.append(x)
            status='A vérifier'; sortie=v('date sortie'); transfer=v('date transfert')
            if isinstance(sortie,(date,datetime)): status='Sorti'
            elif text(sortie): issues.append((n,ref,'Date sortie non valide : '+text(sortie)))
            if text(transfer): issues.append((n,ref,'Transfert à vérifier : '+text(transfer)))
            groups[ref].append(dict(line=n,description=desc,serials=list(dict.fromkeys(x.strip() for x in serial.split('/') if x.strip())) or [''],project=text(v('nouvelle référence pymo')) or text(v('référence pymo')), measures=measures,status=status,sortie=text(sortie),transfer=text(transfer),reception=text(v('date de réception')),quantity=text(v('quantité'))))
    finally: wb.close()
    packings=[]; articles=[]; serial_index=defaultdict(set)
    for ref,items in groups.items():
        if len(items)>1: issues.append((items[0]['line'],ref,'N° Pre-packing partagé : vérifier emballage commun'))
        measures=[]
        for i,k in enumerate(('longueur','largeur','hauteur','poids')):
            vals={a['measures'][i] for a in items if a['measures'][i] is not None}
            if len(vals)>1: issues.append((items[0]['line'],ref,'Mesures contradictoires : '+k))
            measures.append(next(iter(vals)) if len(vals)==1 else None)
        statuses={a['status'] for a in items}
        if len(statuses)>1: issues.append((items[0]['line'],ref,'Statuts contradictoires'))
        status=next(iter(statuses)) if len(statuses)==1 else 'A vérifier'
        packings.append(dict(ref=ref,measures=measures,status=status,articles=sum(len(a['serials']) for a in items)))
        for a in items:
            for serial in a['serials']:
                articles.append(dict(ref=ref,serial=serial,**{k:v for k,v in a.items() if k not in ('serials','measures')}))
                if serial: serial_index[serial].add(ref)
    for serial,refs in serial_index.items():
        if len(refs)>1: issues.append(('',', '.join(sorted(refs)),'Série commune : '+serial))
    return dict(packings=packings,articles=articles,issues=issues,reserved=reserved)
