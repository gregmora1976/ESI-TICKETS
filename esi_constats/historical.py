"""Extraction limitée des anciens rapports PDF : aucune conservation du PDF source."""
from datetime import date
from io import BytesIO
from pathlib import PurePath
import hashlib
import re
import unicodedata

import fitz
from PIL import Image

MAX_PDF = 80 * 1024 * 1024
MAX_PAGES = 250
MAX_PHOTOS = 300
MAX_IMAGES_BYTES = 48 * 1024 * 1024
MONTHS = dict(zip("janvier fevrier mars avril mai juin juillet aout septembre octobre novembre decembre".split(), range(1,13)))

def norm(s):
    return " ".join("".join(c for c in unicodedata.normalize("NFKD", str(s or "").casefold()) if not unicodedata.combining(c)).split())

def parse_date(s):
    s=norm(s)
    for pattern in (r'\b(\d{1,2})[./-](\d{1,2})[./-](\d{4})\b', r'\b(\d{1,2})\s+([a-z]+)\s+(\d{4})\b'):
        m=re.search(pattern,s)
        if m:
            try: return date(int(m[3]), int(m[2]) if m[2].isdigit() else MONTHS[m[2]], int(m[1])).isoformat()
            except (ValueError, KeyError): pass
    m=re.search(r'\b(\d{4})-(\d{2})-(\d{2})\b',s)
    if m:
        try: return date.fromisoformat(m[0]).isoformat()
        except ValueError: pass
    return ""

def field(text, label):
    m=re.search(r'(?im)^[ \t]*(?:'+label+r')[ \t]*[:：][ \t]*([^\r\n]+)',text)
    return m[1].strip()[:250] if m else ""

def extract_metadata(texts, filename):
    text="\n".join(texts[:2])
    title=field(text,r"Titre\s*/\s*Dénomination|Titre|Dénomination") or PurePath(filename.replace("\\","/")).stem[:250]
    inventory=field(text,r"Numéro\(s\)\s+d['’]inventaire|Numéro\s+d['’]inventaire|N[°º]\s*inventaire|Réf(?:érence)?\s+œuvre")
    raw_date=field(text,r"Date\s+du\s+constat|Date\s+de\s+constat|Date")
    # Keep meaningful historical text, not repeated report headers and page footers.
    observations=[]
    if inventory: observations.append("N° inventaire : "+inventory)
    for page in texts:
        for line in page.splitlines():
            line=line.strip()
            n=norm(line)
            if not line or re.match(r"^(?:constat d['’]etat|photographies et releves|identification$|titre\s*/|titre\s*:|denomination\s*:|date du constat\s*:|date de constat\s*:|lieu du constat\s*:|client/commanditaire\s*:|par\s*:|auteur\s*:|numero\(s\) d['’]inventaire|numero d['’]inventaire)",n): continue
            if re.fullmatch(r".*\d{2}/\d{2}/\d{4}\s*-\s*\d+/\d+",line): continue
            if line not in observations: observations.append(line)
    obs="\n".join(observations)
    ref=re.match(r"^([A-Z]{2,6}\s*[- ]?\s*\d{2,8})(?!\d)",title,re.I)
    esi=re.search(r"\bESI-\d+\b",text,re.I)
    return dict(titre=title,client=field(text,r"Client\s*/\s*commanditaire|Client"),
                dossier=field(text,r"N[°º]\s*(?:de\s+)?dossier(?:\s+ESI)?|Dossier(?:\s+ESI)?"),
                lieu=field(text,r"Lieu\s+du\s+constat|Lieu"),
                operateur=field(text,r"Par|Opérateur")[:150], date=parse_date(raw_date),
                inventaire=inventory,reference=ref[1].strip() if ref else "",
                esi=esi[0].upper() if esi else "",observations=obs[:5000],
                observations_truncated=len(obs)>5000)

def category(text):
    # Do not infer damage from visual appearance or negated prose.
    for line in text.splitlines():
        n=norm(line).strip(" :")
        if n in ("anomalies","alterations","degradations","dommages"): return "Anomalies"
        if n in ("emballage","conditionnement"): return "Emballage"
        if n in ("etat general","vue generale","vues generales"): return "État général"
        if n in ("avant intervention","apres intervention"): return "Avant intervention" if n.startswith("avant") else "Après intervention"
    return "Autre"

def image_regions(page):
    # Bounding boxes in page coordinates: render the displayed pixels, including
    # graphic overlays/annotations rather than extracting raw image XObjects.
    candidates=[]
    for info in page.get_image_info():
        box=fitz.Rect(info["bbox"]) & page.rect
        if box.is_empty or box.width<65 or box.height<65 or info["width"]<150 or info["height"]<150: continue
        if box.get_area()<page.rect.get_area()*0.025: continue
        if any((box & other).get_area()>=0.97*min(box.get_area(),other.get_area()) for other in candidates): continue
        candidates.append(box)
    # A vector-only/flattened photographic page may lack image XObjects.
    if not candidates and not page.get_text().strip() and page.rect.get_area()>0:
        candidates=[page.rect]
    return sorted(candidates,key=lambda b:(round(b.y0/8),b.x0))

def extract_pdf(raw, filename):
    if not 0<len(raw)<=MAX_PDF or not raw.startswith(b'%PDF-'):
        raise ValueError("PDF invalide ou trop volumineux (80 Mio maximum).")
    try:
        doc=fitz.open(stream=raw,filetype='pdf')
    except Exception as exc:
        raise ValueError("PDF illisible.") from exc
    with doc:
        if doc.needs_pass: raise ValueError("PDF protégé par mot de passe.")
        if not 0<len(doc)<=MAX_PAGES: raise ValueError("250 pages maximum par PDF.")
        texts=[]; images=[]; total=0
        for index,page in enumerate(doc):
            # Reject pathological page geometry before rendering.
            if not 1<=page.rect.width<=14400 or not 1<=page.rect.height<=14400: raise ValueError("Dimensions de page invalides.")
            text=page.get_text()[:20000]; texts.append(text)
            for box in image_regions(page):
                if len(images)>=MAX_PHOTOS: raise ValueError("300 photographies maximum par PDF.")
                zoom=min(3,1800/max(box.width,box.height))
                pix=page.get_pixmap(matrix=fitz.Matrix(zoom,zoom),clip=box,colorspace=fitz.csRGB,alpha=False,annots=True)
                im=Image.frombytes("RGB",(pix.width,pix.height),pix.samples)
                out=BytesIO(); im.save(out,"JPEG",quality=86,optimize=True)
                data=out.getvalue(); total+=len(data)
                if len(data)>4*1024*1024: raise ValueError('Une image extraite dépasse 4 Mio.')
                if total>MAX_IMAGES_BYTES: raise ValueError("Photos extraites trop volumineuses : scindez le PDF.")
                images.append(dict(page=index+1,categorie=category(text),sha256=hashlib.sha256(data).hexdigest(),data=data))
        meta=extract_metadata(texts,filename)
        return dict(sha256=hashlib.sha256(raw).hexdigest(),metadata=meta,images=images,pages=len(doc),text_detected=bool("".join(texts).strip()))
