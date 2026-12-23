"""Non-regression tests with a simulated DB and genuine PDF/Pillow extraction."""
import base64
import hashlib
from io import BytesIO
from pathlib import Path
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs
from uuid import uuid4

import fitz
from flask import Flask, g
from PIL import Image

from esi_constats import bp, article_history, portal_rows
from esi_constats.historical import extract_pdf, parse_date
from client_pymo import bp as client_bp

def make_pdf():
    doc=fitz.open()
    page=doc.new_page()
    page.insert_text((40,60),"Constat d'état\nPar : ATMANE\nDate du constat : 03 août 2026\nLieu du constat : LOUVRES\nClient/commanditaire : PYMO\nTitre/Dénomination : DIV 1440 FAUTEUIL CLIFFORD\nNuméro(s) d'inventaire : 10004194",fontname='helv',fontsize=12)
    im=Image.new('RGB',(800,600),(145,125,110)); b=BytesIO(); im.save(b,'JPEG')
    page=doc.new_page(); page.insert_text((50,50),'Anomalies',fontsize=12)
    page.insert_image(fitz.Rect(55,100,540,470),stream=b.getvalue())
    raw=doc.tobytes();doc.close();return raw

class Tests(unittest.TestCase):
    def setUp(self):
        self.raw=make_pdf();self.reports={};self.pics={};self.files={};self.role='ADMIN';self.queries=[]
        app=Flask(__name__,template_folder=str(Path(__file__).parent/'templates'))
        app.secret_key='test-secret'
        @app.before_request
        def login(): g.esi_user=dict(id='u1',profil=self.role)
        app.extensions['constats_db']=self.db
        app.extensions['constats_article_public']=lambda a:a
        app.extensions['constats_article_select']='*'
        app.extensions['client_pymo_services']={'db':self.db}
        app.register_blueprint(bp);app.register_blueprint(client_bp)
        self.client=app.test_client()
        self.token={'X-Constats-CSRF':'valid'}
        with self.client.session_transaction() as s:s['constats_csrf']='valid'
        self.root='/constats/import-historique'
        self.addCleanup(patch.stopall)
        patch('esi_constats.historical_routes.dossier_items',return_value=[dict(esi_id='ESI-1',kind='ARTICLE',reference='DIV 1440',description='Fauteuil',members=[])]).start()
        patch('esi_constats.historical_routes.storage',side_effect=self.storage).start()
    def storage(self,method,path,data=None,mime=None):
        if method=='POST': self.files[path]=data
        elif method=='GET':return self.files[path]
    def db(self,method,table,query='',payload=None):
        self.queries.append((method,table,query))
        params={k:v[0] for k,v in parse_qs(query).items()}
        if table=='articles':
            return [dict(esi_id='ESI-1',reference='DIV 1440',description='Fauteuil',client='PYMO',dossier='100530',categorie_metier='ARTICLE',oeuvre_inventaire='10004194')]
        data=self.reports if table=='esi_constats' else self.pics
        rows=list(data.values())
        for k,v in params.items():
            if k in ('id','constat_id','historical_sha256','statut','client','historical_pending','deleted_at'):
                if v.startswith('eq.'):
                    val=v[3:]
                    rows=[r for r in rows if str(r.get(k,False if k=='historical_pending' else None)).lower()==val.lower()]
                elif v=='is.null': rows=[r for r in rows if r.get(k) is None]
                elif v=='not.is.null': rows=[r for r in rows if r.get(k) is not None]
                elif v=='ilike.PYMO':rows=[r for r in rows if r.get(k)=='PYMO']
        if method=='GET':return [r.copy() for r in rows]
        if method=='POST':
            for r in payload:
                if r['id'] in data: raise RuntimeError('23505')
                data[r['id']]=r.copy()
            return payload
        if method=='PATCH':
            for r in rows:r.update(payload)
            return [r.copy() for r in rows]
        raise AssertionError(method)
    def analyze(self):
        return self.client.post(self.root+'/analyser',data={'pdf':(BytesIO(self.raw),'test.pdf')},headers=self.token)
    def start(self,a,**overrides):
        data=dict(a['metadata'],token=a['token'],categories=[p['categorie'] for p in a['images']],
                  dossier='100530',target_esi='ESI-1')
        data.update(overrides)
        return self.client.post(self.root+'/initialiser',json=data,headers=self.token)
    def upload(self,rid,index,p):
        return self.client.post(self.root+'/'+rid+'/photo/'+str(index),data={'photo':(BytesIO(base64.b64decode(p['data'])),'photo.jpg')},headers=self.token)
    def finish(self,rid): return self.client.post(self.root+'/'+rid+'/terminer',json={},headers=self.token)
    def test_extract_real_pdf(self):
        a=extract_pdf(self.raw,'ancien.pdf')
        self.assertEqual(a['metadata']['inventaire'],'10004194')
        self.assertEqual(a['metadata']['reference'],'DIV 1440')
        self.assertEqual(a['metadata']['date'],'2026-08-03')
        self.assertEqual(a['metadata']['operateur'],'ATMANE')
        self.assertEqual(a['images'][0]['categorie'],'Anomalies')
        self.assertEqual(hashlib.sha256(a['images'][0]['data']).hexdigest(),a['images'][0]['sha256'])
        self.assertEqual(parse_date('13/08/2026'),'2026-08-13')
    def test_bad_pdf_and_access(self):
        self.role='DEMANDEUR'; self.assertEqual(self.analyze().status_code,403)
        self.role='GESTIONNAIRE';self.assertEqual(self.client.post(self.root+'/analyser',data={'pdf':(BytesIO(b'not a PDF'),'bad.pdf')},headers=self.token).status_code,400)
        self.assertEqual(self.client.post(self.root+'/initialiser',json={}).status_code,403)
        self.assertEqual(self.client.post(self.root+'/initialiser',json={'token':'fake'},headers=self.token).status_code,400)
    def test_import_resume_duplicate_and_trash(self):
        self.role='GESTIONNAIRE'
        r=self.analyze();self.assertEqual(r.status_code,200);a=r.json
        self.assertEqual(len(a['candidates']),1)
        self.assertEqual(self.start(a,target_esi='ESI-OTHER').status_code,400)
        self.assertEqual(self.start(a,date='').status_code,400)
        r=self.start(a);self.assertEqual(r.status_code,200);rid=r.json['id']
        self.assertEqual(self.client.get('/constats/'+rid).status_code,404)
        self.assertEqual(self.client.get('/constats/espace-client/'+rid).status_code,404)
        self.assertEqual(self.finish(rid).status_code,409)
        self.assertEqual(self.upload(rid,0,dict(data=base64.b64encode(b'wrong').decode())).status_code,400)
        self.assertEqual(self.upload(rid,0,a['images'][0]).status_code,200)
        a2=self.analyze().json;self.assertEqual(a2['existing']['id'],rid)
        self.assertEqual(self.start(a2).json['uploaded'],[0])
        self.assertEqual(self.upload(rid,0,a['images'][0]).status_code,200)
        self.assertEqual(len(self.pics),1)
        self.assertEqual(len(self.files),3)
        self.assertTrue(all(k.endswith('.jpg') for k in self.files))
        self.assertEqual(self.finish(rid).status_code,200)
        self.assertFalse(self.reports[rid]['historical_pending'])
        self.assertEqual(self.reports[rid]['finished_at'][:10],'2026-08-03')
        self.assertTrue(self.analyze().json['duplicate'])
        self.assertEqual(self.client.post('/constats/'+rid+'/supprimer',headers=self.token).status_code,403)
        self.assertEqual(self.client.get('/constats/corbeille').status_code,403)
        self.role='ADMIN'
        self.assertEqual(self.client.post('/constats/'+rid+'/supprimer').status_code,403)
        self.assertEqual(self.client.post('/constats/'+rid+'/supprimer',headers=self.token).status_code,302)
        self.assertEqual(self.client.get('/constats/'+rid).status_code,404)
        self.assertEqual(self.client.get('/constats/'+rid+'/pdf').status_code,404)
        self.assertEqual(self.client.get('/constats/espace-client/'+rid).status_code,404)
        self.assertEqual(self.client.get('/client-pymo/constats/'+rid+'/pdf').status_code,404)
        self.assertEqual(self.client.get('/constats/'+rid+'/photo/'+next(iter(self.pics))+'/original').status_code,404)
        self.assertTrue(self.analyze().json['trashed'])
        self.assertEqual(self.client.get('/constats/corbeille').status_code,200)
        self.role='GESTIONNAIRE';self.assertEqual(self.client.post('/constats/'+rid+'/restaurer',headers=self.token).status_code,403)
        self.role='ADMIN';self.assertEqual(self.client.post('/constats/'+rid+'/restaurer',headers=self.token).status_code,302)
        self.assertIsNone(self.reports[rid]['deleted_at'])
        self.assertEqual(self.reports[rid]['statut'],'Terminé')
        self.assertEqual(len(self.pics),1)
        self.assertEqual(self.client.get('/constats/'+rid).status_code,200)
        self.assertEqual(self.client.get('/constats').status_code,200)
    def test_possible_existing_duplicate_and_partial_trash(self):
        old=str(uuid4())
        self.reports[old]=dict(id=old,owner_id='u1',client='PYMO',dossier='100530',target_esi='ESI-1',
                               titre='Ancien import',statut='Terminé',created_at='2026-08-03T00:00:00+00:00',historical_pending=False)
        a=self.analyze().json
        dup=self.start(a)
        self.assertEqual(dup.status_code,409);self.assertTrue(dup.json['possible_duplicate'])
        rid=self.start(a,confirm_duplicate=True).json['id']
        self.assertEqual(self.client.get(self.root).status_code,200)
        self.assertEqual(self.client.post('/constats/'+rid+'/supprimer',headers=self.token).status_code,302)
        self.assertTrue(self.analyze().json['trashed'])
        self.assertEqual(self.client.post('/constats/'+rid+'/restaurer',headers=self.token).status_code,302)
        self.assertEqual(self.analyze().json['existing']['id'],rid)
        self.assertEqual(self.client.get('/constats/'+rid).status_code,404)
    def test_latest_client_pymo_history_and_panel(self):
        active, deleted, pending = (str(uuid4()) for _ in range(3))
        base=dict(client='PYMO',dossier='100530',statut='Terminé',created_at='2026-08-03T00:00:00+00:00',
                  target_esi='ESI-1',owner_id='u1',historical_sha256='example',historical_pending=False)
        self.reports[active]=dict(base,id=active,titre='PYMO visible')
        self.reports[deleted]=dict(base,id=deleted,titre='PYMO corbeille invisible',deleted_at='2026-08-04T00:00:00+00:00')
        self.reports[pending]=dict(base,id=pending,titre='PYMO import incomplet',historical_pending=True)
        self.role='CLIENT_PYMO'
        response=self.client.get('/client-pymo/constats')
        self.assertEqual(response.status_code,200)
        self.assertIn(b'PYMO visible',response.data)
        self.assertNotIn(b'PYMO corbeille invisible',response.data)
        self.assertNotIn(b'PYMO import incomplet',response.data)
        response=self.client.get('/client-pymo/constats?panel='+active)
        self.assertEqual(response.status_code,200)
        self.assertIn(b'PDF complet',response.data)
        for rid in (deleted,pending):
            for url in ('/client-pymo/constats?panel='+rid,'/client-pymo/constats/'+rid,
                        '/client-pymo/constats/'+rid+'/pdf','/client-pymo/constats/'+rid+'/photo/'+str(uuid4())+'/thumb'):
                self.assertEqual(self.client.get(url).status_code,404)
    def test_role_visibility(self):
        self.assertEqual(self.client.get(self.root).status_code,200)
        for role in ['GESTIONNAIRE','DEMANDEUR','OPERATEUR','AGENT_PYMO','CLIENT_PYMO']:
            self.role=role
            self.assertEqual(self.client.get('/constats/corbeille').status_code,403)
            self.assertEqual(self.client.post('/constats/'+str(uuid4())+'/restaurer',headers=self.token).status_code,403)
            self.assertEqual(self.client.get(self.root).status_code,200 if role=='GESTIONNAIRE' else 403)

if __name__=='__main__':unittest.main()
