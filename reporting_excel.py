"""Excel exports from the same filtered reporting data as the web pages."""
from io import BytesIO
from datetime import datetime
from zoneinfo import ZoneInfo
import json
from flask import send_file, request
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill
from openpyxl.utils import get_column_letter


def sheet(wb, title, columns, rows):
    ws=wb.create_sheet(title)
    ws.append([label for key,label in columns])
    for row in rows:
        values=[]
        for key,label in columns:
            value=row.get(key)
            if isinstance(value,(dict,list)):
                value=json.dumps(value,ensure_ascii=False)
            values.append(value)
        ws.append(values)
        for c in ws[ws.max_row]:
            if c.data_type=='f': c.data_type='s'
            if isinstance(c.value,float): c.number_format='#,##0.000'
    for c in ws[1]:
        c.font=Font(bold=True,color='FFFFFF'); c.fill=PatternFill('solid',fgColor='174F79')
    ws.freeze_panes='A2'; ws.auto_filter.ref=ws.dimensions
    for col in ws.columns:
        ws.column_dimensions[get_column_letter(col[0].column) ].width=min(55,max(14,max(len(str(c.value or '')) for c in col)+2))
    return ws


def workbook():
    wb=Workbook(); wb.remove(wb.active); return wb


def download(wb,name):
    out=BytesIO(); wb.save(out); out.seek(0)
    date=datetime.now(ZoneInfo('Europe/Paris')).date().isoformat()
    return send_file(out,as_attachment=True,download_name=f'ESI_{name}_{date}.xlsx',mimetype='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',max_age=0)


def generic_columns(rows):
    keys=list(dict.fromkeys(k for row in rows for k in row))
    return [(k,k.replace('_',' ').capitalize()) for k in keys] or [('id','Identifiant')]


def register_reporting_excel(app):
    reports={'aller-voir','devis','caisse','utilisateurs','scans-caisses'}
    @app.after_request
    def export_reporting(response):
        name=request.path.removeprefix('/api/reporting/')
        if not request.path.startswith('/api/reporting/') or name not in reports or request.args.get('export')!='xlsx' or response.status_code!=200 or not response.is_json:
            return response
        data=response.get_json(); wb=workbook()
        if name=='scans-caisses':
            def matches(e):
                q=request.args
                return (not q.get('start') or e['day']>=q['start']) and (not q.get('end') or e['day']<=q['end']) and all(not q.get(k) or e.get(k)==q[k] for k in ('dossier','operator','action')) and q.get('search','').strip().lower() in ' '.join(str(e.get(k,'')) for k in ('esi_id','reference','dossier','client','projet')).lower()
            rows=[e for e in data['events'] if matches(e)]; grouped={}
            for e in rows:
                a=grouped.setdefault(e['esi_id'],dict(e,count=0)); a['count']+=1
            cols=[('esi_id','N° ESI'),('reference','Packing'),('dossier','Dossier'),('client','Client'),('projet','Projet'),('label','Opération'),('display_date','Date et heure'),('operator','Opérateur'),('location','Lieu')]
            sheet(wb,'Caisses',cols+[('count','Nombre opérations')],grouped.values())
            sheet(wb,'Opérations',cols,rows)
        else:
            rows=data.get('rows',[])
            if name=='utilisateurs':
                rows=[dict({k:v for k,v in r.items() if k!='par_type'}, **{'Type - '+k:v for k,v in r.get('par_type',{}).items()}) for r in rows]
            sheet(wb,'Détail',generic_columns(rows),rows)
            if 'undated_rows' in data: sheet(wb,'Sans date RDV',generic_columns(data['undated_rows']),data['undated_rows'])
            summary=[]
            for k,v in data.items():
                if isinstance(v,list): continue
                if isinstance(v,dict):
                    summary.extend({'indicateur':k.replace('_',' ')+' / '+a,'valeur':b} for a,b in v.items())
                else: summary.append({'indicateur':k.replace('_',' '),'valeur':v})
            sheet(wb,'Synthèse',[('indicateur','Indicateur'),('valeur','Valeur')],summary)
        sheet(wb,'Filtres',[('k','Filtre'),('v','Valeur')],[{'k':k,'v':v} for k,v in request.args.items() if k!='export'])
        return download(wb,name)
