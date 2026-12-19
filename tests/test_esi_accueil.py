import unittest
from urllib.parse import parse_qs
from esi_accueil import recent_tickets
from esi_navigation import home_for, permitted_page

class AccueilTests(unittest.TestCase):
    def test_demandeur_only_own_rows(self):
        def db(method, table, query, timeout):
            self.assertEqual((method, table, timeout), ("GET", "tickets", 5))
            self.assertEqual(parse_qs(query)["raw_json->>created_by_email"], ['eq."test@example.test"'])
            return [{"id":"D1","author":"test@example.test","module":"Fiche de caisse","status":"En cours"},
                    {"id":"D2","author":"other@example.test"},
                    {"id":"D3","author":None},
                    {"id":"D4","author":"test@example.test","module":"Avis d'arrivée","status":"En cours"},
                    {"id":"D5","author":"test@example.test","module":"Demande de devis","status":"Annulé"}]
        rows = recent_tickets(db,"DEMANDEUR","TEST@example.test")
        self.assertEqual([r["id"] for r in rows], ["D1","D4","D5"])
        self.assertEqual([r["detail"] for r in rows], [True,False,False])
        self.assertTrue(all("author" not in r for r in rows))
    def test_manager_scope(self):
        def db(method,table,query,timeout):
            self.assertIn("raw_json->>circuitCaisse.neq.DECO",parse_qs(query)["or"][0])
            return [{"id":"M1","module":"Fiche de caisse","status":"En cours","circuit":"MUSEE"},
                    {"id":"M2","module":"Fiche de caisse","status":"En cours","circuit":"DECO"},
                    {"id":"M3","module":"Demande de devis","status":"Terminé"},
                    {"id":"M4","module":"Avis d'arrivée","status":"En cours"}]
        self.assertEqual([x["id"] for x in recent_tickets(db,"GESTIONNAIRE","")],["M1"])
    def test_other_roles_no_ticket_query(self):
        def fail(*args,**kw): self.fail("Unexpected data query")
        for role in ["ADMIN","OPERATEUR","CAISSERIE","AGENT_PYMO","UNKNOWN"]:
            self.assertEqual(recent_tickets(fail,role,"x"),[])
        self.assertEqual(recent_tickets(fail,"DEMANDEUR",""),[])
    def test_homes(self):
        expected={"DEMANDEUR":"/accueil","GESTIONNAIRE":"/accueil","ADMIN":"/accueil","OPERATEUR":"/operateur","CAISSERIE":"/caisserie","AGENT_PYMO":"/agent-pymo"}
        for role,home in expected.items():
            self.assertEqual(home_for(role),home)
            self.assertTrue(permitted_page(home,role))
            self.assertEqual(permitted_page("/accueil",role),role in ("DEMANDEUR","GESTIONNAIRE","ADMIN"))
    def test_bounded_projection(self):
        def db(*args,**kw):
            return [{"id":str(i),"author":"a","module":"Fiche de caisse","secret":"not returned"} for i in range(75)]
        rows=recent_tickets(db,"DEMANDEUR","a")
        self.assertEqual(len(rows),50)
        self.assertNotIn("secret",rows[0])

if __name__=="__main__": unittest.main()
