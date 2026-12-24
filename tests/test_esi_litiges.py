import hashlib
import unittest
from unittest.mock import patch
from flask import Flask, g
from esi_litiges import normalize_subject, validate_mail, register_litiges

def fixture(subject="TR: RE: LITIGE 123456"):
    mid = "<fictional@example.invalid>"
    return dict(format_version=2,id_import=hashlib.sha256(("message:"+mid).encode()).hexdigest(),
        message_id=mid,objet=subject,date_reception="2026-01-01T10:00:00+01:00",contenu_texte="Test fictif.",
        declarant_nom="Test",declarant_adresse="test@example.invalid",references_suggerees={"dossiers":["123456"]},
        categories_suggerees=["Transport"],pieces_jointes=[])

class LitigeTests(unittest.TestCase):
    def setUp(self):
        self.app=Flask(__name__)
        self.app.secret_key="test-key"
        self.rows={}
        self.role=None
        @self.app.before_request
        def principal():
            if self.role:
                g.esi_user={"id":"test","profil":self.role}
        def db(method, table, query="", payload=None, prefer=None):
            if method == "POST" and table=="qualite_mails":
                row=payload[0]
                if row["id_import"] in self.rows: return []
                self.rows[row["id_import"]]=row
                return [row]
            return []
        register_litiges(self.app,db)
        self.client=self.app.test_client()

    def test_subjects(self):
        for subject in ("LITIGE","TR: LITIGE 123456","FW: RE: LITIGE 123456","LITIGE-123456"):
            self.assertTrue(validate_mail(fixture(subject))["objet_normalise"].startswith("LITIGE"))
        for subject in ("ANOMALIE", "TR: ANOMALIE 123456", "ANOMALIE-123456"):
            self.assertTrue(validate_mail(fixture(subject))["objet_normalise"].startswith("ANOMALIE"))
        for subject in ("Réunion ANOMALIE", "ANOMALIES", "Réunion LITIGE","LITIGES","LITIGEUX","TR: Réunion LITIGE"):
            with self.assertRaises(ValueError): validate_mail(fixture(subject))

    def test_duplicate_and_token(self):
        with patch.dict("os.environ",{"ESI_AUTH_ENABLED":"1","ESI_LITIGES_IMPORT_TOKEN":"x"*40}):
            self.assertEqual(self.client.post("/api/litiges/import",json=fixture()).status_code,401)
            headers={"Authorization":"Bearer "+"x"*40}
            self.assertEqual(self.client.post("/api/litiges/import",json=fixture(),headers=headers).status_code,201)
            repeat=self.client.post("/api/litiges/import",json=fixture(),headers=headers)
            self.assertEqual(repeat.status_code,200)
            self.assertTrue(repeat.json["duplicate"])
            self.assertEqual(len(self.rows),1)

    def test_access(self):
        self.assertEqual(self.client.get("/litiges").status_code,403)
        self.role="GESTIONNAIRE"
        self.assertEqual(self.client.get("/litiges").status_code,403)
        self.role="ADMIN"
        self.assertEqual(self.client.post("/litiges/mail/"+"a"*64+"/qualifier",data={}).status_code,403)

    def test_disabled(self):
        with patch.dict("os.environ",{"ESI_AUTH_ENABLED":"0","ESI_LITIGES_IMPORT_TOKEN":"x"*40}):
            self.assertEqual(self.client.post("/api/litiges/import",json=fixture()).status_code,503)

if __name__=="__main__": unittest.main()
