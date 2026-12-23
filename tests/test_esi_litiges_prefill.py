import unittest
from esi_litiges_prefill import suggest_mail, resolve_client

BASE={"declarant_nom":"Collaborateur Test","declarant_adresse":"test@esi.invalid",
      "date_reception":"2026-12-23T12:00:00+01:00","categories_suggerees":["Transport"]}

class PrefillTests(unittest.TestCase):
    def suggest(self,body):
        return suggest_mail({**BASE,"contenu_texte":body})

    def test_forwarded_signature(self):
        item=self.suggest("Voir ci-dessous.\n\nDe : Alice Exemple <alice@musee.invalid>\nEnvoyé : 22 décembre 2026\nÀ : ESI\nObjet : Incident\n\nIncident du 21 décembre 2026 : retard de livraison.\n\nCordialement,\nAlice Exemple\nMusée Exemple\nTéléphone : +33 1 23 45 67 89\nAdresse : 1 rue Exemple")
        self.assertEqual(item["date_incident"],"2026-12-21")
        self.assertEqual(item["etablissement"],"Musée Exemple")
        self.assertIn("à confirmer",item["lieu_source"])
        self.assertNotIn("Téléphone",item["description"])
        self.assertFalse(any(key.startswith("contact_") for key in item))

    def test_repeated_forward(self):
        quoted="De : Alice <alice@example.invalid>\nEnvoyé : hier\nÀ : ESI\nObjet : Litige\n\n"
        v=self.suggest(quoted+"Merci.\n\n"+quoted+"Retard de l’équipe, camion supplémentaire.")
        self.assertIn("camion",v["description"])

    def test_multiple_categories(self):
        item=suggest_mail({**BASE,"contenu_texte":"Retard du camion et casse pendant la manutention.","categories_suggerees":["Transport","Dommage","Transport"]})
        self.assertEqual(item["categories"],["Dommage matériel","Retard"])
        self.assertEqual(item["activites"],["Transport","Manutention"])
        self.assertEqual(suggest_mail({**BASE,"categories_suggerees":[]})["categories"],[])

    def test_dates(self):
        for body in ("Livraison le 21/12/2026","Incident du 31/02/2026","Incident du 24/12/2026",
                     "Incident du 21/12/2026 et incident du 22/12/2026"):
            self.assertEqual(self.suggest(body)["date_incident"],"")
        self.assertEqual(self.suggest("Date de l'incident : 21/12/2026")["date_incident"],"2026-12-21")

    def test_multiple_senders(self):
        header=lambda name: f"De : {name} <{name}@example.invalid>\nEnvoyé : hier\nÀ : ESI\nObjet : Litige\n\nIncident\n\n"
        item=self.suggest(header("alice")+header("bob"))
        self.assertEqual(item["etablissement"],"")
        self.assertFalse(any(key.startswith("contact_") for key in item))

    def test_client_lookup(self):
        self.assertEqual(resolve_client(lambda *a,**k:[{"client":"Client A"},{"client":"client a"}],"123456")[0],["Client A"])
        self.assertEqual(resolve_client(lambda *a,**k:[{"client":"Client A"},{"client":"Client B"}],"123456")[0],["Client A","Client B"])
        self.assertEqual(resolve_client(lambda *a,**k:[],"123456")[0],[])
        def fallback(method,table,*args):
            if table=="tickets":
                return [{"module":"Avis d’arrivée","raw_json":{"avisArrivee":{"client":"Client C"}}}]
            return []
        self.assertEqual(resolve_client(fallback,"123456")[0],["Client C"])

    def test_site_explicit(self):
        item=self.suggest("Lieu du litige : Dépôt fictif\nIncident du 21/12/2026\n\nCordialement,\nCollaborateur Test\nSociété : Société Exemple")
        self.assertEqual(item["etablissement"],"Dépôt fictif")

if __name__=="__main__":
    unittest.main()
