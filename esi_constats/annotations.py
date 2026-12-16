"""Non-destructive, normalized annotations shared by the UI and image exports."""
from io import BytesIO
from math import hypot, isfinite
from PIL import Image, ImageDraw, ImageFont, ImageOps

COLORS = {'#e11d48', '#facc15', '#2563eb', '#ffffff', '#111827'}
WIDTHS = {'fine': .0035, 'normal': .006, 'large': .010}
TYPES = {'arrow', 'ellipse', 'rect', 'pen', 'text'}
MAX_SHAPES = 100
MAX_POINTS = 1000


def validate_annotations(value):
    """Return canonical data or raise ValueError; never accept arbitrary markup."""
    if not isinstance(value, list) or len(value) > MAX_SHAPES:
        raise ValueError('100 annotations maximum par photo.')

    def point(p):
        if (not isinstance(p, list) or len(p) != 2 or
            any(type(n) not in (int, float) or not isfinite(n) or not 0 <= n <= 1 for n in p)):
            raise ValueError('Coordonnées invalides.')
        return [round(n, 6) for n in p]

    result = []
    for shape in value:
        if not isinstance(shape, dict):
            raise ValueError('Annotation invalide.')
        kind, color, width = (shape.get(k) for k in ('type', 'color', 'width'))
        if (not isinstance(kind, str) or kind not in TYPES or
            not isinstance(color, str) or color not in COLORS or
            not isinstance(width, str) or width not in WIDTHS):
            raise ValueError('Outil, couleur ou épaisseur invalide.')
        points = shape.get('points')
        if not isinstance(points, list):
            raise ValueError('Points invalides.')
        if (kind == 'text' and len(points) != 1 or
            kind in ('arrow', 'ellipse', 'rect') and len(points) != 2 or
            kind == 'pen' and not 2 <= len(points) <= MAX_POINTS):
            raise ValueError('Nombre de points invalide.')
        clean = dict(type=kind, color=color, width=width, points=[point(p) for p in points])
        if kind == 'text':
            label = shape.get('text')
            if not isinstance(label, str) or not 1 <= len(label.strip()) <= 80 or any(ord(c) < 32 or ord(c) == 127 for c in label):
                raise ValueError('Texte requis (80 caractères maximum, une ligne).')
            clean['text'] = label.strip()
        result.append(clean)
    return result


def active_annotations(photo):
    return (photo.get('annotations') or []) if photo.get('categorie') == 'Anomalies' else []


def render_annotations(raw, shapes, size, quality=80):
    """Render a fresh JPEG from a source, never overwrite the source."""
    if not shapes:
        return raw
    with Image.open(BytesIO(raw)) as source:
        im = ImageOps.exif_transpose(source).convert('RGB')
    im.thumbnail((size, size), Image.Resampling.LANCZOS)
    draw = ImageDraw.Draw(im)
    w, h = im.size
    unit = min(w, h)
    for s in shapes:
        pts = [(x * w, y * h) for x, y in s['points']]
        color = s['color']
        stroke = max(1, round(unit * WIDTHS[s['width']]))
        if s['type'] == 'pen':
            draw.line(pts, fill=color, width=stroke, joint='curve')
            rad = stroke / 2
            for x, y in (pts[0], pts[-1]):
                draw.ellipse((x-rad, y-rad, x+rad, y+rad), fill=color)
        elif s['type'] == 'text':
            # Pillow's built-in scalable Aileron font (Pillow >= 10.1).
            font_size = max(9, round(unit * .04))
            font = ImageFont.load_default(size=font_size)
            if font.getlength(s['text']) > w - 4:
                font = ImageFont.load_default(size=max(3, int(font_size * (w - 4) / font.getlength(s['text']))))
            x, y = pts[0]
            box = draw.textbbox((0, 0), s['text'], font=font, anchor='lt')
            x = max(0, min(x, w - box[2] - 2))
            y = max(0, min(y, h - box[3] - 2))
            contrast = '#111827' if color in ('#ffffff', '#facc15') else '#ffffff'
            draw.text((x, y), s['text'], fill=color, font=font, anchor='lt',
                      stroke_width=max(1, round(unit * .0015)), stroke_fill=contrast)
        else:
            (x1, y1), (x2, y2) = pts
            if s['type'] == 'arrow':
                length = hypot(x2-x1, y2-y1)
                if length < 1:
                    continue
                dx, dy = (x2-x1)/length, (y2-y1)/length
                head = min(length * .45, max(stroke * 4, unit * .025))
                left = (x2-dx*head-dy*head*.55, y2-dy*head+dx*head*.55)
                right = (x2-dx*head+dy*head*.55, y2-dy*head-dx*head*.55)
                draw.line([pts[0], pts[1]], fill=color, width=stroke)
                draw.line([left, pts[1], right], fill=color, width=stroke, joint='curve')
            else:
                # The stroke is kept inside the selected bounds in both renderers.
                bounds = (min(x1,x2), min(y1,y2), max(x1,x2), max(y1,y2))
                fn = draw.ellipse if s['type'] == 'ellipse' else draw.rectangle
                fn(bounds, outline=color, width=stroke)
    output = BytesIO()
    im.save(output, 'JPEG', quality=quality, optimize=True)
    return output.getvalue()
