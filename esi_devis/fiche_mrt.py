"""MRT manufacturing sheet, based on the 2026 calculation, with explicit fabrication-only adjustments."""
from io import BytesIO
from math import ceil
from pathlib import Path
from datetime import date
from reportlab.pdfgen import canvas
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.colors import HexColor, white
from reportlab.lib.utils import ImageReader

ROOT = Path(__file__).parent
BLUE = '#075985'
INK = '#0f172a'
PALE = '#e0f2fe'
LINE = '#cbd5e1'

def generate_pdf(data, result, info, adjustments):
    f = result['fabrication_mrt']
    allowed = {'C8','C10','C12','C14','F19','G19'}
    if not isinstance(adjustments,dict) or any(k not in allowed or not isinstance(v,str) or len(v)>160 for k,v in adjustments.items()):
        raise ValueError('Textes invalides')
    texts = adjustments
    def display(k, default=None):
        return texts.get(k, f.get(k) if default is None else default)
    b = BytesIO(); c = canvas.Canvas(b, pagesize=landscape(A4)); W,H = landscape(A4)
    c.setTitle('ESI - Fiche de caisse MRT')
    def rect(x,y,w,h,fill,stroke=LINE):
        c.setFillColor(HexColor(fill)); c.setStrokeColor(HexColor(stroke)); c.rect(x,H-y-h,w,h,fill=1,stroke=1)
    def txt(x,y,v,size=10,bold=False,color=INK,maxw=None):
        v=str(v if v is not None else '').replace('\n',' ').replace('\r',' ')
        font='Helvetica-Bold' if bold else 'Helvetica'
        if maxw and c.stringWidth(v,font,size)>maxw:
            size=max(7,size*maxw/c.stringWidth(v,font,size))
        if maxw and c.stringWidth(v,font,size)>maxw:
            raise ValueError('Texte trop long : '+v[:35])
        c.setFont(font,size); c.setFillColor(HexColor(color)); c.drawString(x,H-y,v)
    def header(x,y,w,title):
        rect(x,y,w,20,BLUE,BLUE);txt(x+8,y+14,title,10,True,'#ffffff')
    def field(x,y,label,value,w):
        txt(x,y,label,9,False,'#475569',w*.43);txt(x+w*.45,y,value,10,True,maxw=w*.54)
    def tile(x,y,w,h,label,value):
        rect(x,y,w,h,'#f8fafc')
        txt(x+8,y+12,label,8,False,'#475569',w-16)
        txt(x+8,y+h-7,value,10,True,maxw=w-16)
    def num(v):return f'{float(v):.3f}'.rstrip('0').rstrip('.').replace('.',',')
    def val(k,default=''):
        v=info.get(k,default)
        if not isinstance(v,(str,int,float)) or len(str(v))>160:raise ValueError('Champ invalide : '+k)
        return str(v)
    c.setFillColor(HexColor('#e2e8f0')); c.rect(0,0,W,H,fill=1,stroke=0)
    rect(20,18,W-40,48,PALE)
    c.drawImage(str(ROOT/'logo.png'),28,H-60,width=90,height=37,preserveAspectRatio=True,mask='auto')
    txt(140,49,'FICHE DE CAISSE - MRT',20,True,BLUE)
    txt(655,38,'Version 01',10,True);txt(655,53,date.today().strftime('%d/%m/%Y'),9)
    x=20; right=490; lw=460; rw=W-right-20
    header(x,76,lw,'DIMENSIONS - cm' )
    for i,label in enumerate(['Longueur','Épaisseur','Hauteur']):txt(190+i*90,110,label,10,True)
    ref=' / '.join(v for v in (val('esi').strip(),val('inventaire').strip()) if v) or 'Œuvre'
    existing=f['B19']=='Dimensions ext MRT existant'
    rows=[(ref,[None,None,None] if existing else [f[a] for a in ('C19','D19','E19')])]+[(title,[result['dimensions_'+k+'_'+a] for a in ('longueur','epaisseur','hauteur')]) for title,k in [('Intérieur MRT','interieures'),('Extérieur MRT','exterieures')]]
    for i,(title,ds) in enumerate(rows):
        y=117+i*22;rect(x,y,lw,22,PALE if i==2 else '#ffffff');txt(x+8,y+15,title,11,True,maxw=152)
        for j,v in enumerate(ds):txt(190+j*90,y+15,'—' if v is None else num(ceil(v) if i==2 else v),11,True)
    header(right,76,rw,'CARACTÉRISTIQUES DE FABRICATION')
    for i,(label,a) in enumerate([('Contreplaqué','C8'),('Barres','C10'),('Fermeture','C12'),('Poignées','C14')]):
        y=96+i*27;rect(right,y,rw,27,'#f8fafc' if i%2==0 else '#ffffff');field(right+7,y+18,label,display(a),rw-14)
    header(x,192,lw,'CONFIGURATION MRT')
    for i,(label,a) in enumerate([('Face avant','F19'),('Face arrière','G19')]):
        y=212+i*31;rect(x,y,lw,31,'#ffffff');field(x+8,y+20,label,display(a),lw-16)
    if existing:
        txt(x+8,292,'Dimensions de l’œuvre non renseignées (MRT existant).',10)
    header(right,216,rw,'DONNÉES LOGISTIQUES')
    l,e,h=rows[-1][1]
    for i,(label,v) in enumerate([('Poids estimatif',num(ceil(result['poids_caisse']))+' kg'),('Volume',num(l*e*h/1e6)+' m³'),('Surface au sol',num(l*e/1e4)+' m²'),('Marquage','Français')]):
        y=236+i*30;rect(right,y,rw,30,'#f8fafc' if i%2==0 else '#ffffff');field(right+7,y+19,label,v,rw-14)
    # Historical identification block at bottom of the technical sheet.
    header(x,396,W-40,'IDENTIFICATION DU DOSSIER')
    width=(W-40-12)/3
    for i,(label,v) in enumerate([('Dossier',val('dossier',data.get('dossier',''))),('N° Packing',val('numero')),('Prêteur',val('preteur')),('Titre de l’expo',val('exposition')),('Chargé de projet',val('charge')),('Date mise à dispo',val('date_dispo'))]):
        col=i%3; row=i//3
        xx=x+col*(width+6); yy=416+row*24
        rect(xx,yy,width,24,'#f8fafc');field(xx+7,yy+15,label,v,width-14)
    rect(x,469,W-40,24,'#ffffff')
    txt(x+7,484,'Observations fabrication :',9,False,'#475569')
    txt(x+130,484,val('observations'),9,True,maxw=W-177)
    header(x,500,W-40,'RÉSERVÉ À LA SOCIÉTÉ ESI - CONTRÔLE QUALITÉ')
    qw=(W-40-12)/4
    for i,(label,v) in enumerate([('Poids à vide','........................ kg'),('Poids total','........................ kg'),('Contrôleur','........................'),('Durée','........................')]):
        xx=x+i*(qw+4); rect(xx,520,qw,23,'#ffffff');field(xx+6,535,label,v,qw-12)
    widths=[190,190,W-40-388]
    xx=x
    for w,label,v in zip(widths,['Débit fournitures','Caisse conforme','Observations'],['OUI / NON','OUI / NON','........................................']):
        rect(xx,547,w,25,'#ffffff');field(xx+6,563,label,v,w-12);xx+=w+4
    c.showPage();c.save();return b.getvalue()
