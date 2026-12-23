"""Rapport photographique ESI : copies optimisées, jamais les originaux."""
from io import BytesIO
from collections import Counter
from datetime import datetime
from xml.sax.saxutils import escape
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.utils import ImageReader
from reportlab.platypus import SimpleDocTemplate, Paragraph, Table, TableStyle, Spacer, PageBreak, Image
from PIL import Image as PILImage

NAVY=colors.HexColor('#09253c'); CYAN=colors.HexColor('#0d8cc2'); PALE=colors.HexColor('#f2f7fa'); LINE=colors.HexColor('#d3dee5')

def _format_fr_date(value):
    raw=str(value or '').strip()
    if not raw: return '—'
    raw=raw.replace('Z','+00:00')
    for candidate in (raw, raw[:19], raw[:10]):
        try:
            dt=datetime.fromisoformat(candidate)
            return dt.strftime('%d/%m/%Y')
        except Exception:
            pass
    return raw[:10]

def _constat_reference(r):
    dossier=str(r.get('dossier') or '').strip() or 'SANS-DOSSIER'
    rid=str(r.get('id') or '').replace('-','').upper()
    return f"CT-{dossier}-{rid[:8]}"

def build_pdf(r, photos, load_photo, logo_path, url, category=''):
    out=BytesIO(); w,h=A4; width=w-72
    normal=ParagraphStyle('normal',fontName='Helvetica',fontSize=10,leading=14,textColor=NAVY,splitLongWords=True)
    title=ParagraphStyle('title',parent=normal,fontName='Helvetica-Bold',fontSize=23,leading=28,spaceAfter=12)
    heading=ParagraphStyle('heading',parent=normal,fontName='Helvetica-Bold',fontSize=11,leading=15,textColor=CYAN,spaceAfter=7)
    small=ParagraphStyle('small',parent=normal,fontSize=9,leading=12,textColor=colors.HexColor('#475569'))
    label=ParagraphStyle('label',parent=normal,fontName='Helvetica-Bold',fontSize=9,leading=12)
    def p(value,style=normal): return Paragraph(escape(str(value or '—')).replace('\n','<br/>'),style)
    def header(c,doc):
        c.drawImage(ImageReader(str(logo_path)),36,h-80,width=110,height=49,preserveAspectRatio=True,anchor='w',mask='auto')
        c.setFillColor(NAVY); c.setFont('Helvetica-Bold',17); c.drawString(165,h-47,'CONSTAT PHOTOGRAPHIQUE')
        c.setFont('Helvetica',10); c.drawString(165,h-65,'ESI CONSTATS  |  Rapport de consultation')
        c.setStrokeColor(CYAN); c.setLineWidth(1.3); c.line(36,h-92,w-36,h-92)
        c.setStrokeColor(LINE); c.setLineWidth(.6); c.line(36,43,w-36,43)
        c.setFillColor(NAVY); c.setFont('Helvetica',8); c.drawString(36,29,'ESI FINE ART  |  Reconstitution historique' if r.get('historical_sha256') else 'ESI FINE ART  |  PDF optimisé — originaux en ligne'); c.drawRightString(w-36,29,f'Page {doc.page}')
    doc=SimpleDocTemplate(out,pagesize=A4,leftMargin=36,rightMargin=36,topMargin=110,bottomMargin=58,title='Constat photographique - '+str(r.get('titre','')),author='ESI Fine Art')
    info=[('N° dossier ESI',r.get('dossier')),('Client',r.get('client')),('Lieu du constat',r.get('lieu')),('Opérateur',r.get('operateur')),('Date du constat',_format_fr_date(r.get('finished_at') or r.get('created_at'))),('Référence du constat',_constat_reference(r))]
    if r.get('target_esi'):
        info.insert(2,(str(r.get('target_kind') or 'ÉLÉMENT').upper(),r.get('target_label')))
    t=Table([[p(k,label),p(v)] for k,v in info],colWidths=[132,width-144]); t.setStyle(TableStyle([('BACKGROUND',(0,0),(0,-1),PALE),('GRID',(0,0),(-1,-1),.5,LINE),('VALIGN',(0,0),(-1,-1),'TOP'),('LEFTPADDING',(0,0),(-1,-1),9),('TOPPADDING',(0,0),(-1,-1),7),('BOTTOMPADDING',(0,0),(-1,-1),7)]))
    story=[p('IDENTIFICATION DU CONSTAT',heading),p(r.get('titre'),title),t,Spacer(1,18),p('RELEVÉ PHOTOGRAPHIQUE',heading),p(f'{len(photos)} photographie(s) dans cet export'+(f' — filtre : {category}' if category else ' — toutes catégories'))]
    counts=Counter(x['categorie'] for x in photos)
    if counts: story.extend([Spacer(1,5),p('  |  '.join(f'{k} : {v}' for k,v in counts.items()),small)])
    story.extend([Spacer(1,16),p('OBSERVATIONS',heading),p(r.get('observations') or 'Aucune observation renseignée.'),Spacer(1,16),p('CONSULTATION EN LIGNE',heading),p('Ce constat a été reconstitué à partir d’un PDF historique. Le document PDF d’origine n’est pas conservé dans ESI TICKETS. Les images sont des extraits du document.' if r.get('historical_sha256') else 'Les photographies de ce PDF sont réduites pour faciliter sa diffusion. Les photos d’anomalies annotées affichent les repères enregistrés. Les fichiers originaux sont disponibles dans ESI CONSTATS, sous réserve des droits d’accès.',small),Spacer(1,6),Paragraph('<link href="'+escape(url,{'"':'&quot;'})+'" color="#0284c7"><u>Accéder au constat numérique</u></link>',normal)])
    for i,photo in enumerate(photos):
        if i%2==0: story.extend([PageBreak(),p('PHOTOGRAPHIES ET RELEVÉS',heading)])
        data=load_photo(photo)
        with PILImage.open(BytesIO(data)) as im: iw,ih=im.size
        scale=min((width-28)/iw,245/ih)
        pic=Image(BytesIO(data),width=iw*scale,height=ih*scale)
        cap=ParagraphStyle('cap',parent=label,textColor=colors.HexColor('#b91c1c') if photo['categorie']=='Anomalies' else NAVY)
        block=Table([[p(f'PHOTO {i+1:03d}  |  {photo["categorie"]}'+(' — annotée' if photo.get('annotations') and photo['categorie']=='Anomalies' else ''),cap)],[pic]],colWidths=[width-12]);block.setStyle(TableStyle([('BACKGROUND',(0,0),(0,0),PALE),('BOX',(0,0),(-1,-1),.5,LINE),('ALIGN',(0,1),(0,1),'CENTER'),('TOPPADDING',(0,0),(-1,-1),7),('BOTTOMPADDING',(0,0),(-1,-1),7)]))
        story.extend([block,Spacer(1,12)])
    doc.build(story,onFirstPage=header,onLaterPages=header)
    out.seek(0);return out
