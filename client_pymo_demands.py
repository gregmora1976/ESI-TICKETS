"""Read-only customer projection of the existing PYMO demand register.

No Trello calls, ingestion, mutation or credentials in the projection.
The configured board key is mandatory, including for a detail lookup.
"""
import re
from datetime import datetime
from zoneinfo import ZoneInfo
from pymo_trello_workflow import TABLE, STATUS_LABEL, KINDS, board_key, column_key

FIELDS = (
    "board_key,ticket_no,title,description,kind,status,priority,due_at,"
    "references_detected,labels,attachment_count,trello_column_key,source_list"
)
COLUMNS={"a_faire":"Manutentions · À faire","en_cours":"Manutentions · En cours","termine":"Manutentions · Terminées","etiquettes":"Étiquettes à changer","depart":"Départs / Enlèvements","arrivee":"Avis d’arrivée"}
MAX_TICKET = 2**63 - 1
PAGE_SIZE = 50
PARIS = ZoneInfo("Europe/Paris")


def _text(value):
    return value.strip() if isinstance(value, str) else ""


def _number(value):
    # Reject bools and floats even if they compare equal to an integer.
    return value if type(value) is int and 0 < value <= MAX_TICKET else None


def _strings(value):
    return [v.strip() for v in value if isinstance(v, str) and v.strip()] if isinstance(value, list) else []


def _due(value):
    try:
        date = datetime.fromisoformat(_text(value).replace("Z", "+00:00"))
        return date.astimezone(PARIS).strftime("%d/%m/%Y · %H:%M") if date.tzinfo else ""
    except (ValueError, OverflowError):
        return ""


def public_demand(row, key):
    """Allowlist the customer-facing data, independently of the SQL filter."""
    if not isinstance(row, dict) or row.get("board_key") != key:
        return None
    number = _number(row.get("ticket_no"))
    status = row.get("status")
    if number is None or not isinstance(status, str) or status not in STATUS_LABEL:
        return None
    kind = row.get("kind")
    count = row.get("attachment_count")
    priority = row.get("priority")
    return {
        "ticket_no": number,
        "reference": f"TR-PYMO-{number:04d}",
        "title": _text(row.get("title")) or "(Sans titre)",
        "description": re.sub(r"\n*\[ESI-PYMO:[0-9a-f-]{36}\]$", "", _text(row.get("description"))),
        "column": row.get("trello_column_key") if row.get("trello_column_key") in COLUMNS else (column_key(row.get("source_list")) if status=="a_faire" else status) or status,
        "kind": kind if kind in KINDS and kind != "À qualifier" else "",
        "status": status,
        "status_label": STATUS_LABEL[status],
        "priority": {1: "Important", 2: "Urgent"}.get(priority, "") if type(priority) is int else "",
        "due": _due(row.get("due_at")),
        "references": _strings(row.get("references_detected")),
        "labels": _strings(row.get("labels")),
        "attachment_count": count if type(count) is int and count > 0 else 0,
    }


def list_demands(db, status, q, page, search_filter):
    key = board_key()  # fixed server configuration; never taken from the URL
    if status not in STATUS_LABEL:
        status = "a_faire"
    params = {"select": FIELDS, "board_key": "eq." + key, "status": "eq." + status,
              "order": ("updated_at.desc,ticket_no.desc" if status == "termine" else
                        "priority.desc,due_at.asc.nullslast,ticket_no.asc"),
              "limit": PAGE_SIZE + 1, "offset": (page - 1) * PAGE_SIZE}
    match = re.fullmatch(r"TR-PYMO-(\d{1,19})", q, re.I)
    if match:
        # Exact ESI identifier (no query syntax from user input).
        number = int(match.group(1))
        if not 0 < number <= MAX_TICKET:
            return [], False
        params["ticket_no"] = "eq." + str(number)
    else:
        term = search_filter(("title", "description"), q)
        if term:
            params["or"] = term
    rows = db(TABLE, params)
    records = []
    seen = set()
    for row in rows[:PAGE_SIZE]:
        item = public_demand(row, key)
        if item and item["status"] == status and item["ticket_no"] not in seen:
            records.append(item)
            seen.add(item["ticket_no"])
    return records, len(rows) > PAGE_SIZE


def get_demand(db, number):
    if _number(number) is None:
        return None
    key = board_key()
    rows = db(TABLE, {"select": FIELDS, "board_key": "eq." + key,
                      "ticket_no": "eq." + str(number), "limit": 1})
    if not rows:
        return None
    item = public_demand(rows[0], key)
    return item if item and item["ticket_no"] == number else None



def board_demands(db,q,pages,search_filter):
    key=board_key()
    result=[]
    for column,label in COLUMNS.items():
        page=pages[column]
        params={'select':FIELDS,'board_key':'eq.'+key,'trello_column_key':'eq.'+column,
                'order':'trello_position.asc.nullslast,ticket_no.asc',
                'limit':PAGE_SIZE+1,'offset':(page-1)*PAGE_SIZE}
        match=re.fullmatch(r'TR-PYMO-(\d{1,19})',q,re.I)
        if match:
            number=int(match.group(1))
            if not 0<number<=MAX_TICKET:
                result.append(dict(key=column,label=label,cards=[],page=page,more=False));continue
            params['ticket_no']='eq.'+str(number)
        else:
            term=search_filter(('title','description'),q)
            if term:params['or']=term
        raw=db(TABLE,params)
        cards=[];seen=set()
        for row in raw[:PAGE_SIZE]:
            item=public_demand(row,key)
            if item and item['column']==column and item['ticket_no'] not in seen:
                cards.append(item);seen.add(item['ticket_no'])
        result.append(dict(key=column,label=label,cards=cards,page=page,more=len(raw)>PAGE_SIZE))
    return result
