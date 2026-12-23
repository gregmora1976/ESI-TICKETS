"""Reporting qualité : données des litiges actifs, sans texte des emails ni contacts."""
from collections import Counter
from datetime import date, datetime
from io import BytesIO
from urllib.parse import urlencode
from zoneinfo import ZoneInfo
from flask import abort, render_template, request, send_file
from esi_litiges_classification import NATURES, ACTIVITES

BASES={"signalement":"Date du signalement","incident":"Date du litige","qualification":"Date de qualification"}
STATUSES=("Ouvert","En cours","Clôturé")
UNSET="— Non renseigné —"

def date_only(value, qualification=False):
    if not value:
        return None
    try:
        dt=datetime.fromisoformat(str(value).replace("Z","+00:00"))
        if qualification and dt.tzinfo:
            dt=dt.astimezone(ZoneInfo("Europe/Paris"))
        return dt.date()
    except (ValueError,TypeError):
        return None

def paginated(db,table,params,key):
    offset=0
    seen=set()
    while True:
        batch=db("GET",table,urlencode({**params,"limit":200,"offset":offset}))
        if not isinstance(batch,list):
            raise RuntimeError("Réponse Supabase invalide")
        if not batch:
            break
        for row in batch:
            ident=row[key]
            if ident in seen:
                raise RuntimeError("Pagination instable, actualiser")
            seen.add(ident)
            yield row
        offset+=len(batch)

def load_cases(db):
    fields="id,numero,titre,dossier,client,etablissement,date_incident,created_at,statut,categories,activites,classification_confirmee"
    rows=list(paginated(db,"qualite_litiges",{"select":fields,"supprime_at":"is.null","order":"id.asc"},"id"))
    if not rows:
        return []
    ids={r["id"] for r in rows}
    received={}
    for m in paginated(db,"qualite_mails",{"select":"id_import,litige_id,date_reception","litige_id":"not.is.null","supprime_at":"is.null","order":"id_import.asc"},"id_import"):
        if m["litige_id"] not in ids:
            continue
        d=date_only(m.get("date_reception"))
        if d and (m["litige_id"] not in received or d<received[m["litige_id"]]):
            received[m["litige_id"]]=d
    for r in rows:
        r["signalement"]=received.get(r["id"])
        r["incident"]=date_only(r.get("date_incident"))
        r["qualification"]=date_only(r.get("created_at"),True)
        r["categories"]=list(dict.fromkeys(r.get("categories") or []))
        r["activites"]=list(dict.fromkeys(r.get("activites") or []))
    return rows

def report_filters(args):
    f={key:str(args.get(key,"")).strip() for key in ("du","au","client","etablissement","dossier","nature","activite","statut")}
    if any(len(v)>300 for v in f.values()):
        raise ValueError("Filtre trop long.")
    f["base"]=args.get("base","signalement")
    if f["base"] not in BASES or f["nature"] not in ("",UNSET,*NATURES) or f["activite"] not in ("",UNSET,*ACTIVITES) or f["statut"] not in ("",*STATUSES):
        raise ValueError("Filtre invalide.")
    for key in ("du","au"):
        f[key]=date.fromisoformat(f[key]).isoformat() if f[key] else ""
    if f["du"] and f["au"] and f["du"]>f["au"]:
        raise ValueError("La date de début doit précéder la date de fin.")
    return f

def select_cases(rows,f):
    out=[]
    for r in rows:
        d=r[f["base"]]
        if (f["du"] or f["au"]) and not d:
            continue
        if d and ((f["du"] and d.isoformat()<f["du"]) or (f["au"] and d.isoformat()>f["au"])):
            continue
        if any(f[k] and (r.get(k) or "").strip().casefold()!=f[k].casefold() for k in ("client","etablissement","dossier","statut")):
            continue
        if f["nature"] and f["nature"] not in (r["categories"] or [UNSET]):
            continue
        if f["activite"] and f["activite"] not in (r["activites"] or [UNSET]):
            continue
        out.append(r)
    return sorted(out,key=lambda r:(r[f["base"]] or date.min,r["numero"]),reverse=True)

def bars(counts):
    maximum=max(counts.values(),default=0)
    return [{"label":label,"count":n,"width":round(100*n/maximum,1) if maximum else 0} for label,n in sorted(counts.items(),key=lambda item:(-item[1],item[0].casefold()))]

def summarize(rows,base):
    nature=Counter({key:0 for key in NATURES})
    activity=Counter({key:0 for key in ACTIVITES})
    clients=Counter()
    sites=Counter()
    monthly={}
    statuses=Counter(r["statut"] for r in rows)
    for r in rows:
        nature.update(r["categories"] or [UNSET])
        activity.update(r["activites"] or [UNSET])
        clients[(r.get("client") or "").strip() or UNSET]+=1
        sites[(r.get("etablissement") or "").strip() or UNSET]+=1
        if r[base]:
            month=r[base].strftime("%Y-%m")
            counts=monthly.setdefault(month,[0,0])
            counts[0]+=1
            counts[1]+=r["statut"]=="Clôturé"
    total=len(rows)
    max_month=max((v[0] for v in monthly.values()),default=1)
    return {"total":total,"open":statuses["Ouvert"],"running":statuses["En cours"],"closed":statuses["Clôturé"],
            "rate":round(100*statuses["Clôturé"]/total,1) if total else None,
            "to_review":sum(not r.get("classification_confirmee") for r in rows),
            "undated":sum(not r[base] for r in rows),
            "natures":bars(nature),"activities":bars(activity),"clients":bars(clients),"sites":bars(sites),
            "monthly":[{"month":month,"total":v[0],"closed":v[1],"width":round(100*v[0]/max_month,1),
                        "closed_width":round(100*v[1]/v[0],1)} for month,v in sorted(monthly.items())]}

def excel_export(rows,summary,filters):
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill
    from openpyxl.utils import get_column_letter
    wb=Workbook()
    ws=wb.active;ws.title="Litiges"
    def append(sheet,values):
        sheet.append(values)
        # Force les textes métier en chaînes, même s'ils commencent par "=".
        for cell in sheet[sheet.max_row]:
            if isinstance(cell.value,str):
                cell.data_type="s"
    def style(sheet,widths):
        for cell in sheet[1]:
            cell.font=Font(bold=True,color="FFFFFF")
            cell.fill=PatternFill("solid",fgColor="17354D")
        sheet.freeze_panes="A2"
        for i,width in enumerate(widths,1):
            sheet.column_dimensions[get_column_letter(i)].width=width
    append(ws,["N° litige","Intitulé","Dossier","Client","Établissement","Date signalement","Date incident","Date qualification","Nature","Activités","Statut","Classification validée"])
    for r in rows:
        append(ws,["LIT-"+str(r["numero"]),r["titre"],r["dossier"],r["client"],r["etablissement"],r["signalement"],r["incident"],r["qualification"]," · ".join(r["categories"])," · ".join(r["activites"]),r["statut"],"Oui" if r.get("classification_confirmee") else "À revoir"])
    style(ws,[14,48,15,28,30,18,18,20,45,45,16,24]);ws.auto_filter.ref=ws.dimensions
    syn=wb.create_sheet("Synthèse")
    append(syn,["Indicateur","Valeur"])
    append(syn,["Base de période",BASES[filters["base"]]])
    for key,label in (("du","Du"),("au","Au"),("client","Client"),("etablissement","Établissement"),("dossier","Dossier"),("nature","Nature"),("activite","Activité"),("statut","Statut")):
        append(syn,[label,filters[key] or "Tous"])
    for label,key in (("Total","total"),("Ouverts","open"),("En cours","running"),("Clôturés","closed"),("Taux de clôture (%)","rate"),("À revoir","to_review"),("Sans date","undated")):
        append(syn,[label,summary[key]])
    append(syn,["Note","Un litige peut être compté dans plusieurs catégories. État de clôture actuel."])
    for label,key in (("Nature","natures"),("Activité","activities"),("Client","clients"),("Établissement","sites")):
        sheet=wb.create_sheet(label)
        append(sheet,[label,"Litiges concernés"])
        for r in summary[key]:append(sheet,[r["label"],r["count"]])
        style(sheet,[48,24])
    sheet=wb.create_sheet("Évolution")
    append(sheet,["Mois","Litiges","Dont clôturés actuellement"])
    for m in summary["monthly"]:append(sheet,[m["month"],m["total"],m["closed"]])
    style(sheet,[18,18,32]);style(syn,[34,80])
    buf=BytesIO();wb.save(buf);buf.seek(0)
    return buf

def register_quality_reporting(app,db,admin):
    @app.get("/reporting/qualite")
    def quality_reporting():
        admin()
        try:
            filters=report_filters(request.args)
        except (ValueError,TypeError):
            return "Filtres invalides : vérifier les dates et les valeurs choisies.",400
        try:
            all_rows=load_cases(db)
            rows=select_cases(all_rows,filters)
            stats=summarize(rows,filters["base"])
            if request.args.get("export")=="xlsx":
                response=send_file(excel_export(rows,stats,filters),as_attachment=True,download_name="ESI-Reporting-Qualite.xlsx",mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
                response.headers["Cache-Control"]="private, no-store"
                return response
            options={key:sorted({str(r.get(key) or "").strip() for r in all_rows if str(r.get(key) or "").strip()},key=str.casefold) for key in ("client","etablissement","dossier")}
            return render_template("reporting_qualite.html",stats=stats,rows=rows[:200],filters=filters,options=options,
                                   bases=BASES,natures=(*NATURES,UNSET),activities=(*ACTIVITES,UNSET),statuses=STATUSES,
                                   export_url="/reporting/qualite?"+urlencode({**filters,"export":"xlsx"})),200,{"Cache-Control":"private, no-store"}
        except Exception:
            return "Reporting qualité indisponible. Vérifier la migration SQL.",503
