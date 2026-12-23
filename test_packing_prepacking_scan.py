"""Regression tests for the shared packing/pre-packing scan motor.

Run: python -m unittest -v test_packing_prepacking_scan
Uses a fake DB and request context, without production credentials.
"""
from datetime import datetime, timezone
from io import BytesIO
from types import SimpleNamespace
from threading import Lock
from urllib.parse import parse_qs
from unittest import TestCase, main
from unittest.mock import patch
import packing_operations as scan
import packing_scan_reporting as report


class FakeApp:
    def __init__(self):
        self.routes = {}
        self.logger = SimpleNamespace(exception=lambda *args: None)

    def route(self, path):
        def register(func):
            self.routes[path] = func
            return func
        return register

    get = post = route


class Denied(Exception):
    pass


def abort(code, **kwargs):
    raise Denied(code)


class FakeDB:
    def __init__(self):
        self.articles = [
            dict(esi_id='ESI-1', reference='C-100530-01', dossier='100530', type_objet='CONTENANT',
                 categorie_metier='PACKING', raw_json={}, lieu_stockage='Louvres'),
            dict(esi_id='ESI-2', reference='100530-02', dossier='100530', type_objet='CONTENANT',
                 categorie_metier='PRE-PACKING', raw_json={}, ref_caisse='C-100530-01', ticket_id='ARR-1'),
            dict(esi_id='ESI-3', reference='ART-3', dossier='100530', type_objet='PRODUIT',
                 categorie_metier='ARTICLE', raw_json={}, dernier_colis='100530-02', colis_esi='ESI-2'),
            dict(esi_id='ESI-4', reference='100530-04', dossier='100530', type_objet='CONTENANT',
                 categorie_metier='PRE-PACKING', raw_json={}),
            dict(esi_id='ESI-5', reference='ART-5', dossier='OTHER', type_objet='PRODUIT',
                 categorie_metier='ARTICLE', raw_json={}, dernier_colis='100530-02'),
        ]
        self.audit = []
        self.posts = []

    def __call__(self, method, table, query='', payload=None, prefer=None):
        params = {k:v[0] for k,v in parse_qs(query).items()}
        if method == 'POST':
            assert table == 'utilisateurs_esi_audit'
            self.posts.extend(payload)
            self.audit.extend(dict(date_evenement=row['details']['at'], details=row['details']) for row in payload)
            return None
        assert method == 'GET', (method, table)
        if table == 'articles':
            rows = self.articles[:]
            for field, query_value in params.items():
                if query_value.startswith('eq.'):
                    val = query_value[3:]
                    keys = field.replace('->>', '->').split('->')
                    def get_value(row):
                        for key in keys:
                            row = row.get(key) if isinstance(row, dict) else None
                        return row
                    rows = [r for r in rows if get_value(r) == val]
                elif field == 'esi_id' and query_value.startswith('in.('):
                    values = query_value[4:-1].split(',')
                    rows = [r for r in rows if r['esi_id'] in values]
            return rows[:int(params.get('limit', 100))]
        if table == 'utilisateurs_esi_audit':
            rows = self.audit[:]
            if 'details->>packing_id' in params:
                val = params['details->>packing_id'][3:]
                rows = [r for r in rows if r['details']['packing_id'] == val]
            rows.sort(key=lambda r:r['date_evenement'], reverse=True)
            offset = int(params.get('offset',0))
            return rows[offset:offset+int(params.get('limit',100))]
        if table == 'fiches':
            # Pre-packing ARR ticket must never be treated as a packing fiche.
            raise AssertionError('Unexpected fiche lookup')
        raise AssertionError(table)


class ScanTest(TestCase):
    def setUp(self):
        self.db = FakeDB()
        self.app = FakeApp()
        self.req = SimpleNamespace(headers={'X-ESI-CSRF':'valid'}, args={}, endpoint='packing_history_page',
                                   get_json=lambda **_: self.body)
        self.user = SimpleNamespace(esi_user=dict(id='operator',email='op@example.invalid',profil='OPERATEUR'))
        self.session = {'esi_csrf':'valid','packing_operator':'Test Operator'}
        def fail_ticket(_):
            raise AssertionError('Pre-packing reception ticket must never be loaded by scanner')
        self.ns = dict(supabase_rest_request=self.db, _article_row_to_public=lambda r:dict(r),
                       _ARTICLE_LOCK=Lock(), _article_qr_token=lambda e:'article:'+e,
                       _colis_qr_token=lambda r:'colis:'+r,
                       _colis_articles=lambda ref:[r for r in self.db.articles if r.get('dernier_colis')==ref],
                       _chunks=lambda items,n:[items] if items else [], _in_filter=lambda ids:','.join(ids),
                       load_ticket=fail_ticket, _packing_reference=lambda d,r:'C-'+r,
                       _legacy_packing_reference=lambda d,r:r.removeprefix('C-'),
                       _reporting_paginated_rows=lambda table, query:self.db('GET',table,query))
        self.patch = patch.multiple(scan, request=self.req, session=self.session, g=self.user, abort=abort,
                                    jsonify=lambda **kwargs:kwargs, url_for=lambda endpoint,**kw:'/article/'+kw['esi_id'],
                                    render_template=lambda template, **kwargs:kwargs)
        self.patch.start(); self.addCleanup(self.patch.stop)
        self.report_patch=patch.multiple(report,g=self.user,request=self.req,abort=abort,
                                         jsonify=lambda **kwargs:kwargs,send_file=lambda out,**kwargs:out.getvalue())
        self.report_patch.start(); self.addCleanup(self.report_patch.stop)
        scan.register_packing_operations(self.app,self.ns)
        report.register_packing_scan_reporting(self.app,self.ns)

    def lookup(self, code):
        self.body={'code':code}
        return self.app.routes['/api/operateur/lookup']()

    def action(self, esi, action, location='Louvres'):
        self.body=dict(esi_id=esi,action=action,location=location)
        return self.app.routes['/api/operateur/action']()

    def test_existing_packing_id_and_signed_qr(self):
        for code in ('ESI-1','C-100530-01','https://esi.test/article/ESI-1?k=article%3AESI-1'):
            result=self.lookup(code)
            self.assertEqual(result['packing']['category'],'PACKING')
            self.assertIn('supplier',result['action_labels'])

    def test_legacy_prepacking_qr_manual_and_esi(self):
        for code in ('100530-02','ESI-2','esi2',
                     'https://esi.test/pre-packing/100530-02?k=colis%3A100530-02',
                     'https://esi.test/colis/100530-02?k=colis%3A100530-02',
                     'https://esi.test/article/ESI-2?k=article%3AESI-2'):
            result=self.lookup(code)
            self.assertEqual(result['packing']['esi_id'],'ESI-2')
            self.assertEqual(result['packing']['category'],'PRE-PACKING')
            self.assertEqual([w['esi_id'] for w in result['works']],['ESI-3'])
            self.assertNotIn('supplier',result['action_labels'])

    def test_wrong_signature_and_article_rejected(self):
        self.assertEqual(self.lookup('https://esi.test/pre-packing/100530-02?k=wrong')[1],404)
        self.assertEqual(self.lookup('ESI-3')[1],404)

    def test_ambiguous_ref_refused_but_esi_works(self):
        self.db.articles.append(dict(self.db.articles[1],esi_id='ESI-6'))
        self.assertEqual(self.lookup('100530-02')[1],409)
        self.assertEqual(self.lookup('https://esi.test/colis/100530-02?k=colis%3A100530-02')[1],409)
        self.assertEqual(self.lookup('ESI-2')['packing']['esi_id'],'ESI-2')

    def test_independent_state_and_next_action(self):
        self.assertEqual(self.action('ESI-4','full')['next_action'],'vault')
        self.assertEqual(self.action('ESI-4','vault','Coffre ESI')['next_action'],'load')
        result=self.lookup('ESI-4')
        self.assertEqual(result['parent'],None)
        self.assertEqual(result['history'][0]['state'],'Pleine')
        self.assertEqual(result['next_action'],'load')
        self.assertEqual(self.db.posts[0]['details']['container_category'],'PRE-PACKING')

    def test_supplier_is_rejected_for_prepacking(self):
        result=self.action('ESI-2','supplier')
        self.assertEqual(result[1],400)
        self.assertEqual(self.db.posts,[])

    def test_existing_supplier_path_without_ticket(self):
        result=self.action('ESI-1','supplier')
        self.assertEqual(result['next_action'],'load')
        self.assertEqual(self.db.posts[0]['details']['container_category'],'PACKING')
        self.assertEqual(self.action('ESI-1','supplier')[1],409)

    def test_parent_situation_inherited_no_synthetic_scan(self):
        self.action('ESI-1','load','Louvres')
        result=self.lookup('ESI-2')
        self.assertEqual(result['parent']['movement'],'En transit')
        self.assertEqual(result['parent']['location'],'Louvres')
        self.assertEqual(result['history'],[])
        self.assertEqual(len(self.db.posts),1)
        result=self.action('ESI-2','full','Autre lieu')
        self.assertIn('rattaché',result['warning'])
        self.assertEqual(self.db.articles[1]['ref_caisse'],'C-100530-01')
        self.assertEqual(len(self.db.posts),2)
        result=self.lookup('ESI-2')
        self.assertEqual(result['parent']['location'],'Louvres')
        self.assertEqual(result['history'][0]['location'],'Autre lieu')
        self.db.articles[1]['ref_caisse']=''
        self.assertIsNone(self.lookup('ESI-2')['parent'])

    def test_parent_same_dossier_required(self):
        self.db.articles[0]['dossier']='OTHER'
        result=self.lookup('ESI-2')
        self.assertFalse(result['parent']['resolved'])

    def test_duplicate_action_and_mixed_scan_ids(self):
        self.assertTrue(self.action('ESI-1','load')['ok'])
        self.assertTrue(self.action('ESI-2','load')['ok'])
        self.assertEqual(self.action('ESI-2','load')[1],409)
        self.assertEqual({row['details']['packing_id'] for row in self.db.posts},{'ESI-1','ESI-2'})

    def test_op_authentication_and_csrf(self):
        self.req.headers={}
        with self.assertRaises(Denied):
            self.lookup('ESI-2')
        self.req.headers={'X-ESI-CSRF':'valid'}
        self.user.esi_user['profil']='CLIENT_PYMO'
        with self.assertRaises(Denied):
            self.action('ESI-2','load')

    def test_history_view_prepacking_and_back(self):
        self.action('ESI-2','full')
        self.user.esi_user['profil']='ADMIN'
        self.req.args={'esi_id':'ESI-2','source':'articles'}
        result=self.app.routes['/packing/historique']()
        self.assertEqual(result['d']['category'],'PRE-PACKING')
        self.assertEqual(result['d']['events'][0]['label'],'Réception Pre-packing plein')
        self.assertEqual(result['back'],'/articles?esi_id=ESI-2')

    def test_reporting_categories_and_legacy_events(self):
        self.action('ESI-1','load')
        self.action('ESI-2','full')
        self.db.audit[0]['details'].pop('container_category')  # Legacy R3 entry.
        self.user.esi_user['profil']='ADMIN'
        result=self.app.routes['/api/reporting/scans-caisses']()[0]
        self.assertEqual({e['category'] for e in result['events']},{'PACKING','PRE-PACKING'})
        self.assertEqual(len(result['events']),2)
        self.assertTrue(all(e['available'] for e in result['events']))
        self.req.args={'export':'xlsx','category':'PRE-PACKING'}
        out=self.app.routes['/api/reporting/scans-caisses']()
        from openpyxl import load_workbook
        sheet=load_workbook(BytesIO(out)).active
        self.assertEqual(sheet.max_row,2)
        self.assertEqual(sheet['A2'].value,'PRE-PACKING')


if __name__ == '__main__':
    main()
