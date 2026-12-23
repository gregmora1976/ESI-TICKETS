"""Conservative, deterministic extraction from the stored plain-text email."""
import json
import re
import unicodedata
from datetime import date
from urllib.parse import urlencode

EMAIL = re.compile(r"[A-Z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Z0-9.-]+\.[A-Z]{2,}", re.I)
FROM = re.compile(r"(?im)^\s*(?:De|From)\s*:\s*([^\r\n]+)")
HEADER = re.compile(r"(?i)^\s*(?:Envoy[ée]|Sent|Date|À|A|To|Cc|Objet|Subject)\s*:")
SIGN = re.compile(r"(?im)^\s*(?:bien cordialement|cordialement|bien [àa] vous|sinc[eè]rement|avec mes salutations|kind regards|best regards|regards|salutations|--\s*)[,.!]?\s*$")
PHONE = re.compile(r"(?im)^\s*(?:t[ée]l(?:[ée]phone)?\.?|mobile|portable|phone|direct|gsm|t|m)\s*[:.]?\s*(\+?[\d(). -]{8,30})(?=\s*$)")
MONTHS = {"janvier":1,"fevrier":2,"mars":3,"avril":4,"mai":5,"juin":6,"juillet":7,"aout":8,"septembre":9,"octobre":10,"novembre":11,"decembre":12}
DATE_PATTERN = r"(?:\d{1,2}[./-]\d{1,2}[./-]\d{4}|\d{4}-\d{2}-\d{2}|\d{1,2}(?:er)?\s+[a-zéû]+\s+\d{4})"
DATE_CONTEXT = re.compile(r"(?i)(?:date\s+(?:de|du|d['’])\s*(?:l['’]\s*)?(?:incident|litige|anomalie|dommage)|(?:incident|litige|anomalie|dommage)\s+(?:du|le)|(?:survenu|survenue|intervenu|intervenue)\s+le)\s*[:=-]?\s*(" + DATE_PATTERN + r")\b")
LOCATION = re.compile(r"(?im)^\s*(?:lieu\s+(?:du\s+litige|de\s+l['’]incident)|site\s+(?:du\s+litige|de\s+l['’]incident)|[ée]tablissement\s+(?:concerné|du\s+litige))\s*:\s*([^\r\n]{2,300})")

def clean(value, limit=300):
    return value.strip()[:limit] if isinstance(value,str) and value.strip() not in ("", "-") else ""

def unique(values):
    result = {}
    for value in values:
        value = clean(value)
        if value:
            result.setdefault(" ".join(value.split()).casefold(), value)
    return list(result.values())

def one(values):
    values = unique(values)
    return values[0] if len(values) == 1 else ""

def parse_sender(value):
    email_match = EMAIL.search(value)
    email = email_match.group(0) if email_match else ""
    if email_match:
        name = value[:email_match.start()].strip(' <"\t')
        if not name or name.lower() == "mailto:":
            name = ""
    else:
        name = value.strip(' <"\t')
    return clean(name,300), clean(email,254)

def blocks(text):
    """Split only credible forwarded headers, never a standalone 'De:' line."""
    markers=[]
    for match in FROM.finditer(text):
        following=text[match.end():].splitlines()[:12]
        if sum(bool(HEADER.match(line)) for line in following) >= 2:
            markers.append(match)
    result=[]
    for index,match in enumerate(markers):
        stop=markers[index+1].start() if index+1<len(markers) else len(text)
        block=text[match.end():stop]
        lines=block.splitlines()
        i=0
        while i<len(lines) and (not lines[i].strip() or HEADER.match(lines[i])):
            i+=1
        sender=parse_sender(match.group(1))
        result.append((sender,"\n".join(lines[i:]).strip()))
    return text[:markers[0].start()].strip() if markers else text.strip(), result

def date_iso(value):
    try:
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}",value):
            return date.fromisoformat(value).isoformat()
        fields=re.split(r"[./-]",value)
        if len(fields)==3:
            return date(int(fields[2]),int(fields[1]),int(fields[0])).isoformat()
        fields=value.lower().split()
        month="".join(c for c in unicodedata.normalize("NFD",fields[1]) if not unicodedata.combining(c))
        return date(int(fields[2]),MONTHS[month],int(fields[0].removesuffix("er"))).isoformat()
    except (ValueError, KeyError, IndexError):
        return ""

def labeled(text, pattern):
    return one(re.findall(r"(?im)^\s*(?:"+pattern+r")\s*:\s*([^\r\n]{2,300})",text))

def complaint_score(body):
    """Prefer a substantive report over empty forwards / acknowledgements."""
    main=SIGN.split(body, maxsplit=1)[0].strip()
    words=re.findall(r"(?i)\b(?:incident|litige|anomalie|dommage|casse|choc|retard|ratrd|camion|manquant|erreur|probl[eè]me|avarie|rayure|fissure)\b",main)
    return (len(words),bool(DATE_CONTEXT.search(main)),min(len(main),1000))


def suggest_mail(mail):
    top, forwarded=blocks(mail.get("contenu_texte") or "")
    original=clean(mail.get("declarant_adresse"),254)
    name=clean(mail.get("declarant_nom"),300)
    body=top
    origin="Expéditeur du mail reçu"
    if forwarded:
        # Prefer an external quoted sender over the forwarding collaborator.
        domain=original.rpartition("@")[2].lower()
        external=[(s,b) for s,b in forwarded if s[1] and s[1].rpartition("@")[2].lower()!=domain]
        distinct=[(s,b) for s,b in forwarded if s[1] and s[1].lower()!=original.lower()]
        candidates=external or distinct or [(s,b) for s,b in forwarded if s[1]]
        different=unique(s[1] for s,b in candidates)
        if len(different)==1:
            (name,original),body=max(candidates,key=lambda item:complaint_score(item[1]))
            origin="Auteur proposé d’après un en-tête transféré ; à confirmer"
        elif candidates:
            name=original=""
            body=top
            origin="Plusieurs auteurs dans le fil : contact à renseigner"
        else:
            name=original=""
            body=top
            origin="Auteur d’origine non identifiable dans le transfert"
    signature=SIGN.search(body)
    # Some signatures have no courtesy separator; use an exact author-name line,
    # only near the end. Never filter the original stored mail.
    if not signature and name:
        for candidate in re.finditer(r"(?im)^\s*"+re.escape(name)+r"\s*$",body):
            if len(body)-candidate.end() < 1200:
                signature=candidate
    desc=body[:signature.start()].strip() if signature else body.strip()
    sig=body[signature.end():] if signature and (name or original) else ""
    phone=one(PHONE.findall(sig))
    if phone and not 8<=len(re.sub(r"\D","",phone))<=15:
        phone=""
    org=labeled(sig,r"[ée]tablissement|soci[ée]t[ée]|organisation|company")
    if not org:
        org=one(re.findall(r"(?im)^\s*((?:mus[ée]e|galerie|fondation|ch[âa]teau|centre d['’]art|museum)\s+[^\r\n]{2,150})\s*$",sig))
    address=labeled(sig,r"adresse|address")
    place=one(LOCATION.findall(desc))
    dates=unique(date_iso(value) for value in DATE_CONTEXT.findall(desc))
    incident=dates[0] if len(dates)==1 else ""
    received=clean(mail.get("date_reception"),64)
    if incident and len(received)>=10 and incident>received[:10]:
        incident=""
    cats=mail.get("categories_suggerees") or []
    return {"description":desc[:20000],"contact_nom":name,"contact_email":original,
            "contact_telephone":phone,"contact_organisation":org,"contact_adresse":address,
            "etablissement":place or org,"lieu_source":"Lieu explicitement indiqué dans le texte" if place else ("Organisation de la signature : lieu à confirmer" if org else ""),
            "date_incident":incident,"date_source":"Date explicitement liée à l’incident" if incident else "",
            "contact_source":origin,"categorie":cats[0] if len(cats)==1 else "Autre"}

def resolve_client(db,dossier):
    if not re.fullmatch(r"\d{5,8}",dossier):
        return [],""
    try:
        rows=db("POST","rpc/qualite_clients_dossier","",{"p_dossier":dossier}) or []
        names=unique(row.get("client") for row in rows)
        if names:
            return names,"Base Articles"
        tickets=db("GET","tickets",urlencode({"select":"module,preteur,raw_json","dossier":"eq."+dossier,"limit":201})) or []
        if len(tickets)>200:
            return [],"Trop de tickets pour confirmer un client"
        names=[]
        for row in tickets:
            raw=row.get("raw_json") or {}
            if isinstance(raw,str):
                try:raw=json.loads(raw)
                except ValueError:raw={}
            if not isinstance(raw,dict):raw={}
            module=clean(row.get("module")).replace("’","'")
            if module=="Fiche de caisse":
                names.append(row.get("preteur") or raw.get("preteur"))
            elif module in ("Avis d'arrivée","Demande d'enlèvement","Demande d'enlevement"):
                section=(raw.get("avisArrivee") or raw.get("avis_arrivee")) if module=="Avis d'arrivée" else raw.get("enlevement")
                if isinstance(section,dict):names.append(section.get("client"))
        return unique(names),"Tickets ESI"
    except Exception:
        return [],"Recherche client indisponible"
