"""Document de sortie, sans modification du stock."""
from io import BytesIO
from xml.sax.saxutils import escape
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.platypus import SimpleDocTemplate, Paragraph, Table, TableStyle, Spacer
from reportlab.lib.utils import ImageReader


def build_sortie_pdf(ticket, sortie, rows, logo_path, validated=False):
    buffer = BytesIO()
    navy = colors.HexColor('#09253c')
    cyan = colors.HexColor('#0d8cc2')
    pale = colors.HexColor('#f2f7fa')
    normal = ParagraphStyle('normal', fontName='Helvetica', fontSize=8, leading=11, splitLongWords=True)
    white = ParagraphStyle('white', parent=normal, fontName='Helvetica-Bold', textColor=colors.white)
    heading = ParagraphStyle('heading', parent=normal, fontName='Helvetica-Bold', fontSize=10, leading=14, textColor=cyan)
    def p(value, style=normal):
        return Paragraph(escape(str(value if value not in (None, '') else '—')).replace('\n', '<br/>'), style)
    def header(c, doc):
        w, h = A4
        if logo_path.exists():
            c.drawImage(ImageReader(str(logo_path)), 30, h-81, width=120, height=48, preserveAspectRatio=True, anchor='w', mask='auto')
        c.setFillColor(navy); c.setFont('Helvetica-Bold', 17)
        c.drawString(165, h-43, 'BON DE SORTIE')
        c.setFont('Helvetica', 10); c.drawString(165, h-60, str(ticket.get('id') or ''))
        c.setFont('Helvetica-Bold', 10); c.drawString(165, h-76, 'SORTIE VALIDÉE' if validated else 'PRÉVISIONNEL — SORTIE NON VALIDÉE')
        c.setStrokeColor(cyan); c.line(30, h-91, w-30, h-91)
        c.setFont('Helvetica', 8); c.drawRightString(w-30, 22, f'Page {doc.page}')
    doc = SimpleDocTemplate(buffer, pagesize=A4, leftMargin=30, rightMargin=30, topMargin=106, bottomMargin=38)
    story = [p('INFORMATIONS DOSSIER', heading), Spacer(1,5)]
    info = [('N° dossier', sortie.get('dossier') or ticket.get('dossier')), ('Client', sortie.get('client') or ticket.get('preteur')), ('Projet / exposition', sortie.get('projet') or ticket.get('expo')), ('Chargé de projet', sortie.get('charge_projet') or ticket.get('chargeProjet')), ('Date / heure prévues', ' '.join(filter(None,[sortie.get('date_sortie_prevue'),sortie.get('heure_sortie')]))), ('Type de sortie', sortie.get('type_sortie')), ('Destination', sortie.get('destination')), ('Transporteur', sortie.get('transporteur')), ('Contact / destinataire', sortie.get('contact_destinataire')), ('Référence transport / BL', sortie.get('reference_transport'))]
    if validated:
        info.extend([('Sortie réelle', sortie.get('date_sortie_reelle') or sortie.get('sortie_validee_le')), ('Validée par', sortie.get('validee_par'))])
    info_table = Table([[p(k),p(v)] for k,v in info], colWidths=[140,395])
    info_table.setStyle(TableStyle([('BACKGROUND',(0,0),(0,-1),pale),('GRID',(0,0),(-1,-1),.35,colors.HexColor('#b8c5ce')),('VALIGN',(0,0),(-1,-1),'TOP'),('TOPPADDING',(0,0),(-1,-1),4),('BOTTOMPADDING',(0,0),(-1,-1),4)]))
    story += [info_table, Spacer(1,12), p('ÉLÉMENTS CONCERNÉS',heading), p('Les lignes « Inclus » correspondent au contenu des éléments sélectionnés ; elles ne constituent pas des colis supplémentaires.'), Spacer(1,5)]
    data = [[p(x,white) for x in ('N° ESI','Catégorie','Référence / désignation','Dimensions (cm)','Sélection')]]
    for r in rows:
        dims = ' × '.join(str(r.get(k) or '—') for k in ('longueur_cm','largeur_cm','hauteur_cm'))
        data.append([p(r.get('esi_id')),p(r.get('categorie_metier')),p(' — '.join(str(r.get(k)) for k in ('reference_affichee','description') if r.get(k))),p(dims),p('Directe' if r.get('selected') else 'Inclus')])
    table=Table(data,colWidths=[75,80,205,100,75],repeatRows=1)
    table.setStyle(TableStyle([('BACKGROUND',(0,0),(-1,0),navy),('ROWBACKGROUNDS',(0,1),(-1,-1),[colors.white,pale]),('GRID',(0,0),(-1,-1),.35,colors.HexColor('#b8c5ce')),('VALIGN',(0,0),(-1,-1),'TOP'),('TOPPADDING',(0,0),(-1,-1),5),('BOTTOMPADDING',(0,0),(-1,-1),5)]))
    story += [table, Spacer(1,8),p(f"{sum(bool(r.get('selected')) for r in rows)} élément(s) sélectionné(s) — {len(rows)} ligne(s) au total, contenu compris."),Spacer(1,12),p('OBSERVATIONS / INSTRUCTIONS',heading),p(sortie.get('notes')),Spacer(1,12)]
    if validated and not isinstance(sortie.get('pdf_snapshot'),list):
        story += [p('Ancien bon : listing reconstitué à partir de la Base Articles actuelle.'),Spacer(1,8)]
    sign=Table([[p('Remis par (nom et signature)'),p('Pris en charge par (nom et signature)')],['','']],colWidths=[267.5,267.5],rowHeights=[22,55]); sign.setStyle(TableStyle([('GRID',(0,0),(-1,-1),.5,colors.grey),('BACKGROUND',(0,0),(-1,0),pale),('VALIGN',(0,0),(-1,-1),'TOP')]))
    story.append(sign)
    doc.build(story,onFirstPage=header,onLaterPages=header)
    return buffer.getvalue()
