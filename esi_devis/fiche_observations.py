from reportlab.lib.utils import simpleSplit
from reportlab.lib.colors import HexColor


def draw_observations(c, H, x, y, w, h, info):
    obs = info.get('observations_calage', '')
    if not isinstance(obs, str) or len(obs) > 1200:
        raise ValueError('Observations du calage : 1200 caractères maximum.')
    lines = [line for part in obs.replace('\r\n', '\n').replace('\r', '\n').strip().split('\n') for line in (simpleSplit(part, 'Helvetica', 9, w-16) or [''])]
    if h < 30 or len(lines) > int((h-24)//11)+1 or any(c.stringWidth(line, 'Helvetica', 9)>w-16 for line in lines):
        raise ValueError('Observations du calage trop longues pour la fiche : réduisez le texte ou les retours à la ligne.')
    c.setFillColor(HexColor('#ffffff')); c.setStrokeColor(HexColor('#cbd5e1')); c.rect(x,H-y-h,w,h,fill=1,stroke=1)
    c.setFont('Helvetica',9); c.setFillColor(HexColor('#475569')); c.drawString(x+8,H-y-12,'Observations calage intérieur')
    c.setFillColor(HexColor('#075985'))
    for i,line in enumerate(lines): c.drawString(x+8,H-y-24-i*11,line)
