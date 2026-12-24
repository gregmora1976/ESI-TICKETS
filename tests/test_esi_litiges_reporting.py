import unittest
from datetime import date
from urllib.parse import parse_qs

from esi_litiges_reporting import load_cases, report_filters, select_cases, summarize, excel_export, UNSET, annual_parameters, annual_data, annual_detail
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
        self.assertEqual(wb["Anomalies"].max_row,3)
        self.assertEqual(wb["Anomalies"]["B2"].data_type,"s")
        self.assertIn("Synthèse",wb.sheetnames)
    def test_annual_cohort_and_zero_months(self):
        rows=load_cases(self.db)
        # One prior-year signalement and one fallback qualification in December.
        prior=dict(rows[0],id="c",numero=3,signalement=date(2025,1,1))
        missing=dict(rows[0],id="d",numero=4,signalement=None,qualification=None)
        selected,stats,segments,ticks=annual_data(rows+[prior,missing],2026)
        self.assertEqual(len(selected),2)
        self.assertEqual(stats["total"],2)
        self.assertEqual(len(stats["monthly"]),12)
        self.assertEqual([m["total"] for m in stats["monthly"]],[0]*11+[2])
        self.assertEqual(sum(m["total"] for m in stats["monthly"]),stats["total"])
        self.assertEqual(len(segments),11)
        self.assertEqual(len(ticks),5)
        self.assertEqual(stats["monthly"][0]["x"],0)
        self.assertEqual(stats["monthly"][-1]["x"],100)
        self.assertEqual([r["id"] for r in annual_detail(selected,12,"Retard")],["a"])
        self.assertEqual(annual_detail(selected,1,""),[])
        self.assertEqual([r["id"] for r in annual_detail(selected,0,UNSET)],["b"])
        self.assertEqual(annual_data(rows+[prior],2025)[1]["total"],1)
        empty=annual_data(rows,2024)[1]
        self.assertEqual(len(empty["monthly"]),12)
        self.assertEqual(sum(m["total"] for m in empty["monthly"]),0)
    def test_annual_parameters(self):
        self.assertEqual(annual_parameters({},2026),(2026,0,""))
        self.assertEqual(annual_parameters({"annee":"2025","mois":"12","nature":"Retard"},2026),(2025,12,"Retard"))
        for q in ({"annee":"x"},{"annee":"10000"},{"mois":"13"},{"nature":"Inconnue"}):
            with self.assertRaises(ValueError): annual_parameters(q,2026)
    def test_annual_excel_matches_chart(self):
        rows,stats,_,_=annual_data(load_cases(self.db),2026)
        f=report_filters({"base":"reporting","du":"2026-01-01","au":"2026-12-31"})
        wb=load_workbook(excel_export(rows,stats,f))
        self.assertEqual(wb["Anomalies"].max_row,stats["total"]+1)
        self.assertEqual(wb["Évolution"].max_row,13)
        self.assertEqual(sum(row[1] for row in wb["Évolution"].iter_rows(min_row=2,values_only=True)),stats["total"])
    def test_classification(self):
        nature,activity=suggestions("LITIGE 100530","Retard du camion, rayure et comportement inapproprié de l'équipe.")
        self.assertEqual(nature,["Dommage matériel","Retard","Comportement équipe"])
        self.assertEqual(activity,["Transport"])
        self.assertNotIn("Financier",NATURES)
        self.assertNotIn("Administratif",ACTIVITES)

if __name__=="__main__":
    unittest.main()
