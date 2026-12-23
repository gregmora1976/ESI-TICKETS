"""Taxonomie de qualification ESI. Les libellés historiques du collecteur restent acceptés."""
import re
import unicodedata

NATURES = (
    "Dommage matériel", "Retard", "Perte ou erreur d’identification",
    "Non-conformité technique", "Défaut de protection", "Conditions de conservation",
    "Comportement équipe", "Gestion de projet", "Sécurité", "Autre",
)
ACTIVITES = (
    "Transport", "Manutention", "Installation / accrochage", "Démontage / décrochage",
    "Caisserie", "Emballage / déballage", "Réception / expédition", "Stockage",
    "Gestion de projet",
)
COLLECTOR_CATEGORIES = ("Dommage", "Emballage", "Caisserie", "Transport", "Manutention", "Stockage", "Administratif", "Autre")
LEGACY_NATURES={"Dommage":"Dommage matériel","Autre":"Autre"}
LEGACY_ACTIVITES={"Transport":"Transport","Manutention":"Manutention","Caisserie":"Caisserie","Stockage":"Stockage","Emballage":"Emballage / déballage"}

def normalized(text):
    return "".join(c for c in unicodedata.normalize("NFD",str(text).casefold()) if not unicodedata.combining(c))

NATURE_RULES={
    "Dommage matériel": r"\b(choc|rayure|casse|fissure|deterior\w*|endommag\w*|avarie)\b",
    "Retard": r"\b(retard\w*|ratrd|hors delai|delai non respecte)\b",
    "Perte ou erreur d’identification": r"\b(perdu\w*|perte|introuvable\w*|manquant\w*|inversion\w*|erreur d.identification)\b",
    "Non-conformité technique": r"\b(non.conform\w*|non conforme|consignes? techniques? non respecte\w*)\b",
    "Défaut de protection": r"\b(calage|emballage|protection)\s+(?:est\s+)?(?:inadapte\w*|insuffisant\w*|absent\w*|defaillant\w*)\b|\b(?:absence|defaut)\s+de\s+(?:protection|calage|emballage)\b",
    "Conditions de conservation": r"\b(humidite excessive|temperature (?:excessive|inadequate)|rupture de la chaine climatique|conditions de conservation inadapte\w*)\b",
    "Comportement équipe": r"\b(comportement (?:inapproprie|inacceptable|agressif)|manque de professionnalisme|impolitesse|incivilite\w*|propos deplaces)\b",
    "Gestion de projet": r"\b(mauvaise coordination|manque de coordination|mauvaise planification|defaut de preparation|consignes? non transmises?|erreur de planning|erreur documentaire)\b",
    "Sécurité": r"\b(situation dangereuse|incident de securite|non.respect des consignes de securite|risque de chute)\b",
}
ACTIVITY_RULES={
    "Transport":r"\b(transport|camion\w*|livraison\w*|chauffeur\w*)\b",
    "Manutention":r"\b(manutention\w*|manutentionnaire\w*)\b",
    "Installation / accrochage":r"\b(installation\w*|accrochage\w*)\b",
    "Démontage / décrochage":r"\b(demontage\w*|decrochage\w*)\b",
    "Caisserie":r"\b(caisserie|fabrication de caisse\w*)\b",
    "Emballage / déballage":r"\b(emballage\w*|deballage\w*|calage\w*)\b",
    "Réception / expédition":r"\b(reception\w*|expedition\w*|enlevement\w*)\b",
    "Stockage":r"\b(stockage|entrepot\w*)\b",
    "Gestion de projet":r"\b(coordination|planification|planning|gestion de projet|charge de projet)\b",
}

def suggestions(subject, description):
    # Extrait le texte du signalement retenu, pas la signature ni les autres messages.
    text=normalized(str(subject or "")+"\n"+str(description or ""))
    return ([key for key,pattern in NATURE_RULES.items() if re.search(pattern,text)],
            [key for key,pattern in ACTIVITY_RULES.items() if re.search(pattern,text)])

def confirmed_list(form, key, allowed, default=()):
    values=form.getlist(key)
    if any(v not in allowed for v in values):
        raise ValueError("Classification invalide.")
    return list(dict.fromkeys(values)) or list(default)
