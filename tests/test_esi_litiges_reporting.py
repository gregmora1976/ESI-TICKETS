import unittest
from datetime import date
from urllib.parse import parse_qs

from esi_litiges_reporting import load_cases, report_filters, select_cases, summarize, excel_export, UNSET
from esi_litiges_classification import confirmed_list, NATURES, ACTIVITES, suggestions
from openpyxl import load_workbook

class ReportingTests(unittest.TestCase):
    def setUp(self):
        common=dict(dossier="100530",client="Client A",etablissement="Site A",created_at="2026-12-22T23:30:00Z",date_incident="2026-12-20")
        self.raw=[
          dict(common,id="a",numero=1,titre="=1+1",statut="Clôturé",categories=["Retard","Dommage matériel"],activites=["Transport","Manutention"],classification_confirmee=True),
          dict(common,id="b",numero=2,titre="Erreur",statut="Ouvert",categories=[],activites=[],classification_confirmee=False),
        ]
        self.mails=[
          dict(id_import="1",litige_id="a",date_reception="2026-12-22T10:00:00+01:00"),
          dict(id_import="2",litige_id="a",date_reception="2026-12-21T11:00:00+01:00"),
          dict(id_import="3",litige_id="old",date_reception="2026-12-20T11:00:00+01:00"),
        ]
    def db(self,method,table,q):
        p=parse_qs(q)
        self.assertEqual(p["supprime_at"],["is.null"])
        self.assertNotIn("contenu_texte",p["select"][0])
        data=self.raw if table=="qualite_litiges" else self.mails
        # Simuler un plafond de 1 ligne par page inférieur à la limite demandée.
        offset=int(p["offset"][0])
        return [dict(data[offset])] if offset<len(data) else []
    def test_pagination_dates_and_counts(self):
        rows=load_cases(self.db)
        self.assertEqual(rows[0]["signalement"],date(2026,12,21))
        self.assertEqual(rows[0]["qualification"],date(2026,12,23))
        stats=summarize(rows,"signalement")
        self.assertEqual(stats["total"],2)
        self.assertEqual(stats["closed"],1)
        self.assertEqual(stats["rate"],50)
        self.assertEqual(stats["undated"],1)
        self.assertEqual(stats["to_review"],1)
        counts={v["label"]:v["count"] for v in stats["natures"]}
        self.assertEqual(counts["Retard"],1)
        self.assertEqual(counts["Dommage matériel"],1)
        self.assertEqual(counts[UNSET],1)
        self.assertEqual(stats["monthly"][0]["total"],1)
    def test_filters(self):
        rows=load_cases(self.db)
        self.assertEqual([r["id"] for r in select_cases(rows,report_filters({"nature":"Retard"}))],["a"])
        self.assertEqual([r["id"] for r in select_cases(rows,report_filters({"du":"2026-12-21","au":"2026-12-21"}))],["a"])
        self.assertEqual(len(select_cases(rows,report_filters({"base":"incident","du":"2026-12-20","au":"2026-12-20"}))),2)
        with self.assertRaises(ValueError):report_filters({"du":"2026-12-22","au":"2026-12-20"})
    def test_excel(self):
        f=report_filters({})
        rows=load_cases(self.db)
        wb=load_workbook(excel_export(rows,summarize(rows,f["base"]),f))
        self.assertEqual(wb["Litiges"].max_row,3)
        self.assertEqual(wb["Litiges"]["B2"].data_type,"s")
        self.assertIn("Synthèse",wb.sheetnames)
    def test_classification(self):
        nature,activity=suggestions("LITIGE 100530","Retard du camion, rayure et comportement inapproprié de l'équipe.")
        self.assertEqual(nature,["Dommage matériel","Retard","Comportement équipe"])
        self.assertEqual(activity,["Transport"])
        self.assertNotIn("Financier",NATURES)
        self.assertNotIn("Administratif",ACTIVITES)

if __name__=="__main__":
    unittest.main()
