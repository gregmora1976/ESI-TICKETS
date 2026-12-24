"""Reporting qualité : données des anomalies actives, sans texte des emails ni contacts."""
from collections import Counter
from datetime import date, datetime
from io import BytesIO
from urllib.parse import urlencode
from zoneinfo import ZoneInfo
from flask import abort, render_template, request, send_file
from esi_litiges_classification import NATURES, ACTIVITES

BASES={"signalement":"Date du signalement","incident":"Date de l’anomalie","qualification":"Date de qualification","reporting":"Date du signalement (ou qualification si absente)"}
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
    ws=wb.active;ws.title="Anomalies"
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
    append(ws,["N° anomalie","Intitulé","Dossier","Client","Établissement","Date signalement","Date incident","Date qualification","Nature","Activités","Statut","Classification validée"])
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
    append(syn,["Note","Une anomalie peut être comptée dans plusieurs catégories. État de clôture actuel."])
    for label,key in (("Nature","natures"),("Activité","activities"),("Client","clients"),("Établissement","sites")):
        sheet=wb.create_sheet(label)
        append(sheet,[label,"Anomalies concernées"])
        for r in summary[key]:append(sheet,[r["label"],r["count"]])
        style(sheet,[48,24])
    sheet=wb.create_sheet("Évolution")
    append(sheet,["Mois","Anomalies","Dont clôturées actuellement"])
    for m in summary["monthly"]:append(sheet,[m["month"],m["total"],m["closed"]])
    style(sheet,[18,18,32]);style(syn,[34,80])
    buf=BytesIO();wb.save(buf);buf.seek(0)
    return buf

MONTHS=("Jan.","Fév.","Mars","Avr.","Mai","Juin","Juil.","Août","Sept.","Oct.","Nov.","Déc.")
MONTH_NAMES=("Janvier","Février","Mars","Avril","Mai","Juin","Juillet","Août","Septembre","Octobre","Novembre","Décembre")

def annual_parameters(args, current_year):
    # Strictly parse chart drill-down, never affect the annual headline.
    try:
        year=int(args.get("annee",current_year))
        month=int(args.get("mois",0))
    except (TypeError,ValueError):
        raise ValueError("Année ou mois invalide.")
    nature=args.get("nature","")
    if not 1<=year<=9999 or not 0<=month<=12 or nature not in ("",UNSET,*NATURES):
        raise ValueError("Filtre invalide.")
    return year,month,nature

def annual_data(all_rows,year):
    """A date of first signalement when known; otherwise date of creation."""
    dated=[dict(r,reporting=r.get("signalement") or r.get("qualification")) for r in all_rows]
    rows=sorted((r for r in dated if r["reporting"] and r["reporting"].year==year),
                key=lambda r:(r["reporting"],r["numero"]),reverse=True)
    stats=summarize(rows,"reporting")
    by_month={m["month"]:m for m in stats["monthly"]}
    series=[]
    for i,label in enumerate(MONTHS,1):
        key=f"{year:04d}-{i:02d}"
        m=by_month.get(key,{"total":0,"closed":0})
        series.append(dict(month=key,number=i,label=label,name=MONTH_NAMES[i-1],
                           total=m["total"],closed=m["closed"]))
    # The annual total and all twelve points always use the same cohort.
    stats["monthly"]=series
    top=4*max(1,(max((m["total"] for m in series),default=0)+3)//4)
    for i,m in enumerate(series):
        m["x"]=round(100*i/11,5)
        m["y"]=round(100*(1-m["total"]/top),5)
    segments=[{"left":series[i]["x"],"width":round(series[i+1]["x"]-series[i]["x"],5),
               "y1":series[i]["y"],"y2":series[i+1]["y"]} for i in range(11)]
    ticks=[{"value":top-i*top//4,"y":i*25} for i in range(5)]
    return rows,stats,segments,ticks

def annual_detail(rows,month,nature):
    return [r for r in rows if (not month or r["reporting"].month==month)
            and (not nature or nature in (r["categories"] or [UNSET]))]

def register_quality_reporting(app,db,admin):
    @app.get("/reporting/qualite")
    def quality_reporting():
        admin()
        current_year=datetime.now(ZoneInfo("Europe/Paris")).year
        try:
            year,month,nature=annual_parameters(request.args,current_year)
        except (ValueError,TypeError):
            return "Année, mois ou catégorie invalide.",400
        try:
            all_rows=load_cases(db)
            rows,stats,segments,ticks=annual_data(all_rows,year)
            filters=report_filters({"base":"reporting","du":f"{year:04d}-01-01","au":f"{year:04d}-12-31"})
            if request.args.get("export")=="xlsx":
                response=send_file(excel_export(rows,stats,filters),as_attachment=True,
                                   download_name=f"ESI-Reporting-Qualite-{year}.xlsx",
                                   mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
                response.headers["Cache-Control"]="private, no-store"
                return response
            years={year,current_year,current_year-1}
            for r in all_rows:
                d=r.get("signalement") or r.get("qualification")
                if d: years.add(d.year)
            detail=annual_detail(rows,month,nature) if month or nature else []
            def url(**params):
                return "/reporting/qualite?"+urlencode({"annee":year,**params})
            for m in stats["monthly"]:
                m["url"]=url(mois=m["number"])+"#detail"
            for item in stats["natures"]:
                item["url"]=url(nature=item["label"])+"#detail"
            detail_title=" · ".join([v for v in (MONTH_NAMES[month-1] if month else "",nature) if v])
            return render_template("reporting_qualite.html",stats=stats,annee=year,years=sorted(years,reverse=True),
                                   segments=segments,ticks=ticks,month=month,nature=nature,
                                   detail=detail[:200],detail_total=len(detail),detail_title=detail_title,
                                   clear_url=url(),export_url=url(export="xlsx"),
                                   undated=sum(not (r.get("signalement") or r.get("qualification")) for r in all_rows)),200,{"Cache-Control":"private, no-store"}
        except Exception:
            app.logger.exception("Erreur reporting qualité annuel")
            return "Reporting qualité indisponible. Vérifier la migration SQL.",503
