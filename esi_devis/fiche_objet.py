"""OBJET 1: fabrication sheet from the existing workbook calculation."""
from datetime import date
from io import BytesIO
from math import ceil
from pathlib import Path

from reportlab.lib.colors import HexColor
from reportlab.lib.pagesizes import A4, landscape
from reportlab.pdfgen import canvas
from reportlab.lib.utils import simpleSplit

COMMON = (
    ('C13', 'Contreplaqué'), ('C15', 'Barres'), ('F15', 'Valsem'),
    ('C17', 'Isolant'), ('C19', 'Fermetures'), ('F19', 'Peinture'),
    ('C21', 'Poignées'), ('F21', 'Skis'), ('F25', 'Côtés ouvrants'),
    ('C23', 'Cuvette au-dessus'), ('F23', 'Option'),
)


def extract_fabrication(read):
    """Use effective calculated values, not another dimension/material formula."""
    kind = read('C33')
    calage = [['C33', 'Type de calage', kind]]
    if read('D33') == 'Nombre':
        calage.append(['F33', 'Nombre de calages', read('F33')])
    if str(kind).strip().casefold() != 'aucun':
        foam = read('C100')
        if foam not in (None, '', 0, 'Aucun'):
            calage.append(['C100', 'Mousse du calage', foam])
    calage.extend([['C36', 'Base', read('C36')], ['C35', 'Plateau intérieur', read('C35')]])
    return {
        'dimensions': [read(k) for k in ('C31', 'D31', 'E31')],
        'commun': [[k, label, read(k)] for k, label in COMMON],
        'calage': calage,
        'cuvette': [read(k) for k in ('D39', 'E39', 'F39')] if str(read('C23')).strip().casefold() == 'oui' else None,
    }


def generate_pdf(data, result, info, adjustments):
    f = result['fabrication_objet1']
    allowed = {k for k, _, _ in f['commun'] + f['calage']}
    if not isinstance(adjustments, dict) or any(k not in allowed or not isinstance(v, str) or len(v) > 160 for k, v in adjustments.items()):
        raise ValueError('Textes de fabrication invalides')
    def display(k, v):
        return adjustments.get(k, v)
    def val(k, default=''):
        v = info.get(k, default)
        if not isinstance(v, (str, int, float)) or len(str(v)) > 160:
            raise ValueError('Champ invalide : ' + k)
        return str(v)
    def num(v):
        return f'{float(v):.3f}'.rstrip('0').rstrip('.').replace('.', ',')
    def fmt(v):
        return num(v) if isinstance(v, (int, float)) else str(v if v is not None else '')
    def dimensions(kind):
        return [result['dimensions_' + kind + '_' + a] for a in ('longueur', 'epaisseur', 'hauteur')]

    b = BytesIO()
    W, H = landscape(A4)
    c = canvas.Canvas(b, pagesize=(W, H))
    c.setTitle('ESI - Fiche de caisse OBJET')
    blue, pale, ink, line, muted = '#075985', '#e0f2fe', '#0f172a', '#cbd5e1', '#475569'

    def rect(x, y, w, h, fill='#ffffff', stroke=line):
        c.setFillColor(HexColor(fill)); c.setStrokeColor(HexColor(stroke))
        c.rect(x, H-y-h, w, h, fill=1, stroke=1)
    def txt(x, y, v, size=10, bold=False, color=ink, maxw=None):
        v = fmt(v).replace('\n', ' ').replace('\r', ' ')
        font = 'Helvetica-Bold' if bold else 'Helvetica'
        width = c.stringWidth(v, font, size)
        if maxw and width > maxw:
            size = max(7, size * maxw / width)
            if c.stringWidth(v, font, size) > maxw + 0.1:
                raise ValueError('Texte trop long pour la fiche : ' + v[:45])
        c.setFont(font, size); c.setFillColor(HexColor(color)); c.drawString(x, H-y, v)
    def header(x, y, w, title):
        rect(x, y, w, 20, blue, blue); txt(x+8, y+14, title, 10, True, '#ffffff', w-16)
    def field(x, y, w, h, label, value, accent=False, split=.46):
        rect(x, y, w, h)
        baseline = y + h/2 + 3.3
        txt(x+8, baseline, label, 9, False, muted, w*split-12)
        txt(x+w*split, baseline, value, 11 if accent else 10, True, blue if accent else ink, w*(1-split)-8)
    def center(x, y, text, size=10, color=ink):
        text = fmt(text); c.setFont('Helvetica-Bold', size); c.setFillColor(HexColor(color)); c.drawCentredString(x, H-y, text)

    c.setFillColor(HexColor('#e2e8f0')); c.rect(0, 0, W, H, fill=1, stroke=0)
    x, lw, right = 20, 460, 490
    rw = W-right-20
    rect(x, 18, W-40, 48, pale)
    c.drawImage(str(Path(__file__).with_name('logo.png')), 28, H-60, width=90, height=37, preserveAspectRatio=True, mask='auto')
    txt(140, 49, 'FICHE DE CAISSE - OBJET', 20, True, blue)
    txt(655, 38, 'Version 01', 10, True); txt(655, 53, date.today().strftime('%d/%m/%Y'), 9)

    header(x, 76, lw, 'DIMENSIONS - cm')
    rect(x, 96, lw, 21)
    for i, label in enumerate(('Longueur', 'Largeur', 'Hauteur')):
        center(215+i*100, 110, label)
    outer = dimensions('exterieures')
    for i, (label, ds) in enumerate([('Objet', f['dimensions']), ('Intérieur', dimensions('interieures')), ('Extérieur', [ceil(v) for v in outer])]):
        y = 117+i*22
        rect(x, y, lw, 22); txt(x+8, y+15, label, 11, True)
        for j, v in enumerate(ds):
            center(215+j*100, y+15, v, 11, blue if i == 2 else ink)
    ref = ' / '.join(v for v in (val('esi').strip(), val('inventaire').strip()) if v)
    field(x, 190, lw, 24, 'N° ESI / N° inventaire', ref)

    header(right, 76, rw, 'CARACTÉRISTIQUES DE FABRICATION')
    for i, (k, label, v) in enumerate(f['commun']):
        field(right, 96+i*17, rw, 17, label, display(k, v))
    header(x, 222, lw, 'CALAGE INTÉRIEUR')
    y = 242
    # Reserve room for observations even with all calage rows and a cuvette.
    row_height = 18 if f.get('cuvette') else 21
    for k, label, v in f['calage']:
        field(x, y, lw, row_height, label, display(k, v), accent=True)
        y += row_height
    if f.get('cuvette'):
        field(x, y, lw, row_height, 'Cuvette intérieure (cm)', ' × '.join(num(v) for v in f['cuvette']))
        y += row_height
    obs = info.get('observations_calage', '')
    if not isinstance(obs, str) or len(obs) > 240:
        raise ValueError('Observations du calage : 240 caractères maximum.')
    obs = obs.replace('\r\n', '\n').replace('\r', '\n').strip()
    height = 386 - y
    rect(x, y, lw, height)
    txt(x+8, y+12, 'Observations', 9, False, muted)
    lines = [line for part in obs.split('\n') for line in (simpleSplit(part, 'Helvetica-Bold', 9, lw-110) or [''])]
    if len(lines) > (height-8)//10 or any(c.stringWidth(line, 'Helvetica-Bold', 9) > lw-110 for line in lines):
        raise ValueError('Observations du calage trop longues pour la fiche : réduisez le texte ou les retours à la ligne.')
    for i, line_text in enumerate(lines):
        txt(x+100, y+12+i*10, line_text, 9, True, blue)

    header(right, 290, rw, 'DONNÉES LOGISTIQUES')
    l, e, h = outer
    for i, (label, v) in enumerate([('Poids estimatif', num(ceil(result['poids_caisse']))+' kg'), ('Volume', num(l*e*h/1e6)+' m³'), ('Surface au sol', num(l*e/1e4)+' m²'), ('Marquage', 'Français')]):
        field(right, 310+i*19, rw, 19, label, v)

    header(x, 396, W-40, 'IDENTIFICATION DU DOSSIER')
    width = (W-40-12)/3
    for i, (label, v) in enumerate([('Dossier', val('dossier', data.get('dossier', ''))), ('N° Packing', val('numero')), ('Prêteur', val('preteur')), ('Titre de l’expo', val('exposition')), ('Chargé de projet', val('charge')), ('Date mise à dispo', val('date_dispo'))]):
        field(x+(i%3)*(width+6), 416+(i//3)*24, width, 24, label, v, split=.43)
    field(x, 469, W-40, 24, 'Observations fabrication', val('observations'), split=.19)
    header(x, 500, W-40, 'RÉSERVÉ À LA SOCIÉTÉ ESI - CONTRÔLE QUALITÉ')
    qw = (W-40-12)/4
    for i, (label, v) in enumerate([('Poids à vide', '........................ kg'), ('Poids total', '........................ kg'), ('Contrôleur', '........................'), ('Durée', '........................')]):
        field(x+i*(qw+4), 520, qw, 23, label, v)
    xx = x
    for w, label, v in zip((190, 190, W-40-388), ('Débit fournitures', 'Caisse conforme', 'Observations'), ('OUI / NON', 'OUI / NON', '........................................')):
        field(xx, 547, w, 25, label, v); xx += w+4
    c.showPage(); c.save()
    return b.getvalue()
