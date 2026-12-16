"""Avis d'arrivée prévisionnel, généré à partir du ticket en lecture seule."""
from datetime import datetime
from io import BytesIO
from pathlib import Path
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.utils import ImageReader
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle


def _text(value):
    return str(value).strip() if value is not None else ""


def _planned_qty(item):
    try:
        return max(1, int(float(str(item.get("quantite") or item.get("qty") or 1).replace(",", "."))))
    except (ValueError, TypeError, OverflowError):
        return 1


def _date_fr(value):
    try:
        return datetime.strptime(_text(value), "%Y-%m-%d").strftime("%d/%m/%Y")
    except ValueError:
        return _text(value)


def build_avis_arrivee_pdf(ticket, logo_path):
    """Produit un PDF A4 sans modifier le ticket, les articles ou les réceptions."""
    avis = ticket.get("avisArrivee") or ticket.get("avis_arrivee") or {}
    expediteur = avis.get("expediteur") or {}
    transporteur = avis.get("transporteur") or {}
    items = [item for item in (avis.get("items") or []) if isinstance(item, dict)]
    dossier = avis.get("dossier_ref") or ticket.get("dossier")
    projet = avis.get("projet") or ticket.get("expo") or ticket.get("objet")
    client = avis.get("client") or ticket.get("preteur")
    date_prevue = _date_fr(avis.get("date_reception_prevue") or ticket.get("dateEmballage"))
    reference = _text(ticket.get("id"))
    logo_path = Path(logo_path)

    navy = colors.HexColor("#09253c")
    cyan = colors.HexColor("#0d8cc2")
    pale = colors.HexColor("#f2f7fa")
    line = colors.HexColor("#b8c5ce")
    muted = colors.HexColor("#475569")
    body_width = A4[0] - 72
    normal = ParagraphStyle("normal", fontName="Helvetica", fontSize=8.5, leading=11,
                            textColor=navy, splitLongWords=True)
    label = ParagraphStyle("label", parent=normal, fontName="Helvetica-Bold", fontSize=8)
    white = ParagraphStyle("white", parent=label, textColor=colors.white)
    heading = ParagraphStyle("heading", parent=label, fontSize=10, leading=13,
                             textColor=cyan, keepWithNext=True)
    small = ParagraphStyle("small", parent=normal, fontSize=8, textColor=muted)
    center = ParagraphStyle("center", parent=normal, alignment=1, fontName="Helvetica-Bold")

    def p(value, style=normal, empty="—"):
        text = _text(value) or empty
        # Les valeurs utilisateur restent du texte, jamais du balisage ReportLab.
        return Paragraph(escape(text).replace("\r\n", "\n").replace("\r", "\n").replace("\n", "<br/>"), style)

    def style_table(table, extras=()):
        table.setStyle(TableStyle([
            ("GRID", (0, 0), (-1, -1), 0.4, line),
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("LEFTPADDING", (0, 0), (-1, -1), 5),
            ("RIGHTPADDING", (0, 0), (-1, -1), 5),
            ("TOPPADDING", (0, 0), (-1, -1), 5),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
            *extras,
        ]))
        return table

    def section(title):
        return p(title, heading)

    def header(c, doc):
        w, h = A4
        if logo_path.is_file():
            c.drawImage(ImageReader(str(logo_path)), 36, h - 81, width=118, height=48,
                        preserveAspectRatio=True, anchor="w", mask="auto")
        else:
            c.setFillColor(navy)
            c.setFont("Helvetica-Bold", 24)
            c.drawString(36, h - 63, "ESI")
        c.setFillColor(navy)
        c.setFont("Helvetica-Bold", 18)
        c.drawString(165, h - 43, "AVIS D’ARRIVÉE")
        c.setFont("Helvetica", 10)
        c.drawString(165, h - 60, f"Ticket : {reference}")
        c.setFont("Helvetica-Bold", 10)
        c.drawString(165, h - 76, "PRÉVISIONNEL — NE VAUT PAS BON DE RÉCEPTION")
        c.setStrokeColor(cyan)
        c.setLineWidth(1.3)
        c.line(36, h - 91, w - 36, h - 91)
        c.setFillColor(muted)
        c.setFont("Helvetica", 8)
        c.drawString(36, 24, "ESI — Avis d’arrivée / Document de travail")
        c.drawRightString(w - 36, 24, f"Page {doc.page}")

    buffer = BytesIO()
    doc = SimpleDocTemplate(buffer, pagesize=A4, leftMargin=30, rightMargin=30,
                            topMargin=100, bottomMargin=38, title="Avis d’arrivée " + reference)
    story = [section("INFORMATIONS DOSSIER"), Spacer(1, 4)]
    half = body_width / 2
    info = [
        [p("Dossier principal", label), p(dossier), p("Client", label), p(client)],
        [p("Projet / expo", label), p(projet), p("Coordinateur", label),
         p(avis.get("coordinateur") or ticket.get("chargeProjet"))],
        [p("Réception prévue", label), p(date_prevue, center), p("N° ticket", label), p(reference)],
    ]
    info_style = [
        ("BACKGROUND", (0, 0), (0, -1), pale),
        ("BACKGROUND", (2, 0), (2, -1), pale),
    ]
    story.extend([style_table(Table(info, colWidths=[90, half - 90, 90, half - 90], splitInRow=1), info_style),
                  Spacer(1, 10)])

    contacts = [
        [p("EXPÉDITEUR", white), "", p("TRANSPORTEUR", white), ""],
        [p("Nom", label), p(expediteur.get("nom")), p("Nom", label), p(transporteur.get("nom"))],
        [p("Adresse", label), p(expediteur.get("adresse")), p("Adresse", label), p(transporteur.get("adresse"))],
        [p("Contact", label), p(expediteur.get("contact")), p("Contact", label), p(transporteur.get("contact"))],
        ["", "", p("Référence", label), p(transporteur.get("reference") or ticket.get("ref"))],
    ]
    story.extend([style_table(Table(contacts, colWidths=[62, half - 62, 62, half - 62], repeatRows=1, splitInRow=1), [
        *info_style, ("SPAN", (0, 0), (1, 0)), ("SPAN", (2, 0), (3, 0)),
        ("BACKGROUND", (0, 0), (-1, 0), navy), ("SPAN", (0, 4), (1, 4)),
    ]), Spacer(1, 12)])
    story.extend([section("COMMENTAIRE / CONSIGNES"), Spacer(1, 3),
                  p(avis.get("commentaire") or ticket.get("commentaire")), Spacer(1, 12)])

    story.extend([section("MARCHANDISE PRÉVUE"), p("Liste initialement prévue dans l’avis d’arrivée.", small), Spacer(1, 4)])
    data = [[p(x, white) for x in ("N° dossier", "Projet / expo", "Description", "Référence / N° ESI",
                                     "Dim. (cm) / poids (kg)", "Qté prévue", "Qté constatée (papier)")]]
    for item in items:
        ids = item.get("esi_ids")
        if not isinstance(ids, list) or not ids:
            ids = [item.get("esi_id")] if item.get("esi_id") else []
        ids = [_text(value) for value in ids if _text(value)]
        ref_item = _text(item.get("reference") or item.get("ref"))
        ref_item = "\n".join(filter(None, [ref_item, ", ".join(ids)]))
        dimensions = [_text(item.get(key)) for key in ("longueur_cm", "largeur_cm", "hauteur_cm")]
        dims = " × ".join(value or "—" for value in dimensions) if any(dimensions) else _text(item.get("dimensions"))
        weight = _text(item.get("poids_kg"))
        measures = "\n".join(filter(None, [dims, f"{weight} kg" if weight else ""]))
        row_projet = item.get("projet") if "projet" in item else projet
        data.append([
            p(item.get("dossier") or dossier), p(row_projet), p(item.get("description") or item.get("designation")),
            p(ref_item), p(measures), p(_planned_qty(item), center), "",
        ])
    if items:
        col_widths = [62, 75, 106, 111, 70, 49, body_width - 473]
        table = Table(data, colWidths=col_widths, repeatRows=1, splitInRow=1)
        story.extend([style_table(table, [
            ("BACKGROUND", (0, 0), (-1, 0), navy),
            ("ROWBACKGROUNDS", (0, 1), (-2, -1), [colors.white, pale]),
            ("BACKGROUND", (-1, 1), (-1, -1), colors.white),
            ("TOPPADDING", (0, 1), (-1, -1), 8),
            ("BOTTOMPADDING", (0, 1), (-1, -1), 8),
        ]), Spacer(1, 7), p(f"Total prévu : {sum(_planned_qty(item) for item in items)} article(s)", label)])
    else:
        story.append(p("Aucune marchandise renseignée."))

    story.extend([Spacer(1, 12), section("OBSERVATIONS MANUSCRITES"), Spacer(1, 4),
                  style_table(Table([[""], [""], [""]], colWidths=[body_width], rowHeights=[20, 20, 20])),
                  Spacer(1, 5), p("La réception doit être validée séparément dans ESI TICKETS.", small)])
    doc.build(story, onFirstPage=header, onLaterPages=header)
    return buffer.getvalue()
