"""Tests du parcours de capture différée : stockage, classement, validation."""
import hashlib
import unittest
from io import BytesIO
from unittest.mock import patch
from urllib.parse import unquote
from uuid import uuid4

from flask import Flask, g
from PIL import Image
from esi_constats import bp, PENDING_CATEGORY, DISCARDED_PREFIX

class CaptureTests(unittest.TestCase):
    def setUp(self):
        self.rid, self.pid = str(uuid4()), str(uuid4())
        self.report = dict(id=self.rid, owner_id='u1', client='PYMO', statut='En cours')
        self.rows, self.files = {}, {}
        app = Flask(__name__)
        app.secret_key = 'test-secret'
        @app.before_request
        def login():
            g.esi_user = dict(id='u1', profil='DEMANDEUR')
        app.register_blueprint(bp)
        app.extensions['constats_db'] = self.db
        self.client = app.test_client()
        with self.client.session_transaction() as s:
            s['constats_csrf'] = 'test-token'
        self.headers = {'X-Constats-CSRF': 'test-token'}
        self.root = '/constats/' + self.rid
        self.storage_patch = patch('esi_constats.storage', self.storage)
        self.storage_patch.start()
        self.addCleanup(self.storage_patch.stop)

    def db(self, method, table, query='', payload=None):
        query = unquote(query)
        if table == 'esi_constats':
            if method == 'GET':
                return [self.report.copy()] if self.rid in query else []
            elif method == 'PATCH':
                self.report.update(payload)
                return [self.report.copy()]
        if table == 'esi_constat_photos':
            if method == 'GET':
                rows = [r for r in self.rows.values() if 'constat_id=eq.' + r['constat_id'] in query]
                if '&id=eq.' in query or query.startswith('id=eq.'):
                    rows = [r for r in rows if 'id=eq.' + r['id'] in query]
                return [dict(r) for r in rows]
            if method == 'POST':
                for row in payload:
                    if row['id'] in self.rows:
                        raise ValueError('duplicate')
                    self.rows[row['id']] = dict(row)
                return payload
            if method == 'PATCH':
                return [self.update_row(row,payload) for row in self.rows.values()
                    if 'constat_id=eq.' + row['constat_id'] in query
                    and row['id'] in query.partition('id=in.(')[2].partition(')')[0].split(',')
                    and row['categorie'] == query.partition('&categorie=eq.')[2].split('&')[0]
                    and ('&annotation_revision=' not in query or
                        (query.endswith('annotation_revision=is.null') and row.get('annotation_revision') is None) or
                        query.endswith('annotation_revision=eq.'+str(row.get('annotation_revision'))))]
        raise AssertionError((method,table,query,payload))

    def update_row(self,row,payload):
        row.update(payload)
        return row.copy()

    def storage(self,method,path,data=None,mime=None):
        if method == 'POST':
            if path in self.files: raise AssertionError('original écrasé')
            self.files[path] = data
            return b''
        if method == 'GET': return self.files[path]
        raise AssertionError(method)

    def image_data(self):
        b=BytesIO()
        Image.new('RGB',(32,24),(90,100,110)).save(b,'JPEG')
        return b.getvalue()

    def upload(self,category=PENDING_CATEGORY, photo_id=None):
        data={'photo':(BytesIO(self.image_data()),'test.jpg')}
        if category is not None: data['category']=category
        if photo_id is not None: data['photo_id']=photo_id
        return self.client.post(self.root+'/photo',data=data,headers=self.headers)

    def classify(self,ids,category):
        return self.client.post(self.root+'/photos/classify',json={'ids':ids,'category':category},headers=self.headers)

    def test_upload_pending_and_retry_preserves_original(self):
        first=self.upload(photo_id=self.pid)
        self.assertEqual(first.status_code,200)
        self.assertEqual(first.json['category'],PENDING_CATEGORY)
        original=self.rows[self.pid]['original_path']
        self.assertEqual(hashlib.sha256(self.files[original]).hexdigest(),self.rows[self.pid]['sha256'])
        second=self.upload(photo_id=self.pid)
        self.assertEqual(second.json,first.json)
        self.assertEqual(len(self.rows),1)
        self.assertEqual(len(self.files),3)

    def test_batch_and_finish(self):
        p1=self.upload(category=None).json['id']
        p2=self.upload().json['id']
        self.assertEqual(self.client.post(self.root+'/finish',headers=self.headers).status_code,409)
        result=self.classify([p1,p2],'Anomalies')
        self.assertTrue(result.json['ok'])
        self.assertEqual(result.json['categories'],{p1:'Anomalies',p2:'Anomalies'})
        self.assertTrue(self.classify([p1,p2],'Anomalies').json['ok'])
        self.assertEqual(self.classify([p1],'Emballage').status_code,409)
        self.assertEqual(self.client.post(self.root+'/finish',headers=self.headers).status_code,302)
        self.assertEqual(self.report['statut'],'Terminé')
        self.assertEqual(self.classify([p1],'Anomalies').status_code,409)
        self.assertEqual(self.upload().status_code,409)

    def test_foreign_invalid_csrf_and_existing_category(self):
        pid=self.upload().json['id']
        stranger=str(uuid4())
        self.rows[stranger]=dict(id=stranger,constat_id=str(uuid4()),categorie=PENDING_CATEGORY)
        self.assertEqual(self.classify([pid,stranger],'Emballage').status_code,404)
        self.assertEqual(self.rows[pid]['categorie'],PENDING_CATEGORY)
        self.assertEqual(self.classify([pid],PENDING_CATEGORY).status_code,400)
        self.assertEqual(self.classify(['invalid'],'Emballage').status_code,400)
        self.assertEqual(self.client.post(self.root+'/photos/classify',json={'ids':[pid],'category':'Autre'}).status_code,403)
        self.report['owner_id']='other'
        self.assertEqual(self.classify([pid],'Emballage').status_code,403)

    def test_reclassification_requires_previous_category_and_protects_annotations(self):
        pid=self.upload('Emballage').json['id']
        destination={'ids':[pid],'category':'Anomalies','expected':{pid:'Emballage'}}
        result=self.client.post(self.root+'/photos/classify',json=destination,headers=self.headers)
        self.assertTrue(result.json['ok'])
        self.assertEqual(self.rows[pid]['categorie'],'Anomalies')
        self.rows[pid].update(annotations=[{'type':'arrow'}],annotation_revision=str(uuid4()))
        result=self.client.post(self.root+'/photos/classify',json={'ids':[pid],'category':'État général','expected':{pid:'Anomalies'}},headers=self.headers)
        self.assertEqual(result.status_code,409)
        self.assertEqual(self.rows[pid]['categorie'],'Anomalies')
        self.rows[pid]['annotations']=[]
        result=self.client.post(self.root+'/photos/classify',json={'ids':[pid],'category':'État général','expected':{pid:'Anomalies'}},headers=self.headers)
        self.assertTrue(result.json['ok'])
        self.assertEqual(self.rows[pid]['categorie'],'État général')

    def test_discard_restore_and_finalize(self):
        p1=self.upload().json['id']
        p2=self.upload('Emballage').json['id']
        data={'ids':[p1],'expected':{p1:PENDING_CATEGORY}}
        discarded=self.client.post(self.root+'/photos/discard',json=data,headers=self.headers)
        self.assertTrue(discarded.json['ok'])
        self.assertEqual(self.rows[p1]['categorie'],DISCARDED_PREFIX+PENDING_CATEGORY)
        self.assertEqual(len(self.files),6) # originals retained
        self.assertEqual(self.client.get('/constats/espace-client/'+self.rid+'/photo/'+p1+'/original').status_code,404)
        self.assertTrue(self.client.post(self.root+'/photos/discard',json=data,headers=self.headers).json['ok'])
        restored=self.client.post(self.root+'/photos/restore',json={'ids':[p1],'expected':{p1:DISCARDED_PREFIX+PENDING_CATEGORY}},headers=self.headers)
        self.assertTrue(restored.json['ok'])
        self.assertEqual(self.rows[p1]['categorie'],PENDING_CATEGORY)
        self.assertEqual(self.client.post(self.root+'/finish',headers=self.headers).status_code,409)
        self.assertTrue(self.client.post(self.root+'/photos/discard',json=data,headers=self.headers).json['ok'])
        self.assertEqual(self.client.post(self.root+'/finish',headers=self.headers).status_code,302)
        self.assertEqual(self.client.post(self.root+'/photos/restore',json={'ids':[p1],'expected':{p1:DISCARDED_PREFIX+PENDING_CATEGORY}},headers=self.headers).status_code,409)

    def test_old_categorized_upload_compatible(self):
        result=self.upload('État général')
        self.assertEqual(result.status_code,200)
        self.assertEqual(result.json['category'],'État général')
        self.assertEqual(self.client.post(self.root+'/finish',headers=self.headers).status_code,302)

if __name__ == '__main__': unittest.main()
