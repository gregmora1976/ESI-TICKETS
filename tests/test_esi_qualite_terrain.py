import io
import unittest
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

from flask import Flask, g
from werkzeug.datastructures import MultiDict, FileStorage
from PIL import Image

from esi_litiges import register_litiges
from esi_litiges_classification import NATURES, ACTIVITES
from esi_qualite_terrain import register_terrain, compress_image, make_report_id, TERRAIN_NATURES
from esi_operateur_home import register_operator_home

class TerrainTests(unittest.TestCase):
    def setUp(self):
        self.app = Flask(__name__, template_folder=str(Path(__file__).resolve().parents[1]/"templates"))
        self.app.secret_key = "test-only"
        self.role = "OPERATEUR"
        self.rows = {}
        self.calls = []
        self.nonce = str(uuid4())
        @self.app.before_request
        def principal():
            if self.role:
                g.esi_user = {"id":"operator-test", "profil":self.role, "prenom":"Compte", "nom":"Générique"}
        def db(method, table, query="", payload=None, prefer=None):
            self.calls.append((method,table,query,payload))
            if method == "POST" and table == "qualite_mails":
                row=payload[0]
                if row["id_import"] in self.rows:return []
                self.rows[row["id_import"]]=dict(row,litige_id=None)
                return [row]
            if method=="GET" and table=="qualite_mails":
                if "id_import=eq." in query:
                    key=query.split("id_import=eq.",1)[1].split("&",1)[0]
                    return [self.rows[key]] if key in self.rows else []
                return list(self.rows.values())
            if method=="POST" and table=="rpc/qualite_clients_dossier":
                return [{"client":"Client fictif"}]
            return []
        register_litiges(self.app,db)
        register_terrain(self.app,db)
        register_operator_home(self.app)
        self.client=self.app.test_client()
        with self.client.session_transaction() as s:
            s["esi_csrf"]="csrf-test"
            s["packing_operator"]="Test Opérateur"
    def submit(self, **fields):
        defaults=[("operator_name","Test Opérateur"),("nonce",self.nonce),("dossier","123456"),("categories",TERRAIN_NATURES[0]),("categories",TERRAIN_NATURES[1]),("activites",ACTIVITES[0])]
        data=MultiDict([(k,v) for k,v in defaults if k not in fields])
        for k,v in fields.items():
            for item in v if isinstance(v,list) else [v]:data.add(k,item)
        return self.client.post("/api/qualite-terrain",data=data,headers={"X-ESI-CSRF":"csrf-test"})
    def test_submit_categories_and_retry(self):
        r=self.submit();self.assertEqual(r.status_code,201)
        row=next(iter(self.rows.values()))
        self.assertEqual(row["references_suggerees"]["terrain"]["categories"],list(TERRAIN_NATURES[:2]))
        self.assertEqual(row["references_suggerees"]["terrain"]["activites"],[ACTIVITES[0]])
        self.assertEqual(row["declarant_nom"],"Test Opérateur")
        self.assertEqual(row["contenu_texte"],"")
        self.assertEqual(self.submit().status_code,200)
        self.assertEqual(len(self.rows),1)
        self.assertFalse(any(c[0]=="POST" and c[1]=="qualite_litiges" for c in self.calls))
    def test_permissions_validation(self):
        self.assertEqual(self.client.post("/api/qualite-terrain",data={}).status_code,403)
        self.assertEqual(self.submit(categories=["Invalid"]).status_code,400)
        self.assertEqual(self.submit(categories=[]).status_code,400)
        self.assertEqual(self.submit(dossier="bad").status_code,400)
        self.assertEqual(self.submit(dossier="").status_code,201)
        self.assertEqual(self.client.get("/litiges").status_code,403)
        self.role="CLIENT_PYMO";self.assertEqual(self.submit().status_code,403)
        self.role=None;self.assertEqual(self.client.get("/qualite-terrain").status_code,403)
    def test_admin_prefill_and_inbox(self):
        self.submit(description="Observation exacte : retard");self.role="ADMIN"
        r=self.client.get("/litiges")
        self.assertEqual(r.status_code,200)
        self.assertIn(b"Terrain",r.data)
        ident=next(iter(self.rows))
        r=self.client.get("/litiges/mail/"+ident)
        self.assertEqual(r.status_code,200)
        self.assertIn(b"Observation exacte",r.data)
        self.assertIn(b"Client fictif",r.data)
        self.assertIn(b'value="Retard" checked',r.data)
    def test_generic_login_needs_individual_identity(self):
        with self.client.session_transaction() as session:
            session.pop("packing_operator",None)
        for path in ("/operateur/accueil","/qualite-terrain"):
            response=self.client.get(path)
            self.assertEqual(response.status_code,200)
            self.assertIn(b'id="operatorIdentity"',response.data)
            self.assertNotIn(b'Compte G',response.data)
        self.assertEqual(self.submit().status_code,403)
        self.assertEqual(self.client.get("/api/qualite-terrain/client?dossier=123456").status_code,403)
        with self.client.session_transaction() as session:
            session["packing_operator"]="Test Opérateur"
        self.assertIn(b"Bonjour Test Op",self.client.get("/operateur/accueil").data)
        self.assertEqual(self.submit().status_code,201)
        row=next(iter(self.rows.values()))
        self.assertEqual(row["declarant_nom"],"Test Opérateur")
        self.assertEqual(row["references_suggerees"]["terrain"]["operateur"],"Test Opérateur")
        self.assertEqual(row["references_suggerees"]["terrain"]["user_id"],"operator-test")

    def test_change_operator_invalidates_stale_form(self):
        self.assertEqual(self.submit().status_code,201)
        with self.client.session_transaction() as session:
            session["packing_operator"]="Second Opérateur"
        self.assertEqual(self.submit().status_code,409)
        self.assertEqual(self.submit(operator_name="Second Opérateur").status_code,409)
        self.nonce=str(uuid4())
        self.assertEqual(self.submit(operator_name="Second Opérateur").status_code,201)
        self.assertEqual(len(self.rows),2)
        self.assertEqual(list(self.rows.values())[-1]["declarant_nom"],"Second Opérateur")

    def test_page_and_client(self):
        r=self.client.get("/qualite-terrain")
        self.assertEqual(r.status_code,200)
        for cat in TERRAIN_NATURES:self.assertIn(('value="'+cat+'"').encode(),r.data)
        self.assertIn(b'name="packing_reference"',r.data)
        self.assertIn(b'name="description"',r.data)
        self.assertLess(r.data.index(b'id="mic"'),r.data.index(b'id="description"'))
        self.assertEqual(r.data.count(b'capture="environment"'),3)
        self.assertNotIn(b'value="Retard"',r.data)
        self.assertEqual(self.client.get("/api/qualite-terrain/client?dossier=123456").json["client"],"Client fictif")
    def test_scanner_packing_prefill_and_persistence(self):
        r=self.client.get("/qualite-terrain?dossier=123456&reference=C-123456-01")
        self.assertEqual(r.status_code,200)
        self.assertIn(b'value="123456"',r.data)
        self.assertIn(b'value="C-123456-01"',r.data)
        self.assertEqual(self.submit(packing_reference="ESI-123",description="Coin abîmé").status_code,201)
        row=next(iter(self.rows.values()))
        refs=row["references_suggerees"]
        self.assertEqual(refs["terrain"]["reference"],"ESI-123")
        self.assertEqual(refs["terrain"]["reference_type"],"packing")
        self.assertEqual(refs["articles"],[])
        self.assertEqual(row["contenu_texte"],"Coin abîmé")
        self.role="ADMIN"
        detail=self.client.get("/litiges/mail/"+row["id_import"])
        self.assertIn(b"Packing / Pre-packing",detail.data)
        self.assertIn(b"ESI-123",detail.data)
        source=(Path(__file__).resolve().parents[1]/"templates"/"packing_operator.html").read_text()
        self.assertIn("reference:current.reference||current.esi_id||''",source)

    def test_photo_validation_and_admin_guard(self):
        im=Image.new("RGB",(300,200),"white");out=io.BytesIO();im.save(out,format="PNG");out.seek(0)
        data=compress_image(FileStorage(stream=out,filename="fake.png"))
        self.assertTrue(data.startswith(b"\xff\xd8"))
        self.assertEqual(self.submit(photo_litige=(io.BytesIO(b"bad"),"bad.jpg")).status_code,400)
        self.assertEqual(self.client.get("/litiges/terrain/"+make_report_id("operator-test",self.nonce)+"/photo/0").status_code,404)
    @staticmethod
    def photo(color="white"):
        out=io.BytesIO()
        Image.new("RGB",(32,32),color).save(out,format="JPEG")
        out.seek(0)
        return out,"photo.jpg"

    def test_three_photos_separate_bon_and_litige(self):
        with patch("esi_qualite_terrain.private_bucket"), patch("esi_qualite_terrain.storage_request",return_value=b"{}"):
            r=self.submit(photo_bon=self.photo(),photo_litige=[self.photo("red"),self.photo("blue")])
        self.assertEqual(r.status_code,201)
        row=next(iter(self.rows.values()))
        self.assertEqual([p["type"] for p in row["pieces_jointes"]],["bon","litige","litige"])
        self.assertEqual([p["nom"] for p in row["pieces_jointes"]],["Photo du bon.jpg","Photo de l’anomalie 1.jpg","Photo de l’anomalie 2.jpg"])
        self.role="ADMIN"
        detail=self.client.get("/litiges/mail/"+row["id_import"])
        self.assertIn(b"Photo du bon.jpg",detail.data)
        self.assertIn("Photo de l’anomalie 2.jpg".encode(),detail.data)

    def test_photo_limits_and_legacy_compatibility(self):
        self.assertEqual(self.submit(photo_bon=[self.photo(),self.photo()]).status_code,400)
        self.assertEqual(self.submit(photo_litige=[self.photo(),self.photo(),self.photo()]).status_code,400)
        self.assertEqual(self.submit(photo_bon=self.photo(),photos=self.photo()).status_code,400)
        self.assertEqual(self.submit(categories=["CAISSE","Retard"]).status_code,400)
        with patch("esi_qualite_terrain.private_bucket"), patch("esi_qualite_terrain.storage_request",return_value=b"{}"):
            self.assertEqual(self.submit(categories=["Retard"],photos=self.photo()).status_code,201)
        row=next(iter(self.rows.values()))
        self.assertEqual(row["references_suggerees"]["terrain"]["categories"],["Retard"])
        self.assertEqual(row["pieces_jointes"][0]["type"],"photo")

    def test_photo_persistence_mock_storage(self):
        im=Image.new("RGB",(32,32),"white");out=io.BytesIO();im.save(out,format="JPEG");out.seek(0)
        with patch("esi_qualite_terrain.private_bucket"), patch("esi_qualite_terrain.storage_request",return_value=b"{}") as storage:
            self.assertEqual(self.submit(photo_bon=(out,"photo.jpg")).status_code,201)
            self.assertEqual(storage.call_count,1)
        row=next(iter(self.rows.values()))
        self.assertTrue(row["pieces_jointes"][0]["terrain_path"].startswith(row["id_import"]+"/"))
        self.assertEqual(row["pieces_jointes"][0]["type"],"bon")
        self.role="ADMIN"
        with patch("esi_qualite_terrain.private_bucket"), patch("esi_qualite_terrain.storage_request",return_value=b"jpeg-fictive"):
            r=self.client.get("/litiges/terrain/"+row["id_import"]+"/photo/0")
            self.assertEqual(r.status_code,200)
            self.assertEqual(r.mimetype,"image/jpeg")

if __name__=="__main__":unittest.main()
