import os,unittest,ast,io
from unittest.mock import patch
from pathlib import Path
from types import SimpleNamespace
from jinja2 import Environment,FileSystemLoader,select_autoescape
from client_pymo_create import create_request,validate,validate_attachment,can_create,OUTBOX
from client_pymo_demands import board_demands, public_demand,COLUMNS
from pymo_trello_workflow import TABLE
from test_client_pymo_demands import ROW,KEY,search_filter

B='a'*24; L='b'*24; C='c'*24; TOKEN='11111111-1111-4111-8111-111111111111'
FORM={'request_id':TOKEN,'title':'Constat USA_516','description':'Consignes','references':'USA_516','column':'a_faire','priority':'normal','due':'2026-12-24T11:00'}
USER={'id':'client-1','profil':'CLIENT_PYMO'}
ROOT=Path(__file__).parent
class DB:
    def __init__(self):self.row=None;self.calls=[];self.linked=False
    def __call__(self,method,table,query='',payload=None,**kwargs):
        self.calls.append((method,table,query,payload))
        if table==OUTBOX:
            if method=='POST':
                if self.row:return []
                self.row=payload[0].copy();return [self.row]
            if method=='PATCH':self.row.update(payload);return [self.row]
            if method=='GET':return [self.row]
        if table.startswith('rpc/'):self.linked=True;return 1
        if table==TABLE:return [{'card_id':C}] if self.linked else []
        raise AssertionError(table)
class G:
    def __init__(self,fail=False):self.posts=[];self.fail=fail
    def context(self):return B,[{'id':L,'name':'Manutentions : À faire','idBoard':B,'closed':False}]
    def _write_json(self,m,p,params):
        self.posts.append((m,p,params))
        if self.fail:raise TimeoutError()
        return {'id':C,'idBoard':B,'idList':L}
    def read_one(self,cid,bid):return {},{'card_id':cid}
    def upload_client_attachment(self,*args):self.upload=args;return 'd'*24
class Creation(unittest.TestCase):
    def setUp(self):
        env=patch.dict(os.environ,TRELLO_BOARD_ID=KEY,TRELLO_ENABLED='true',TRELLO_WRITE_ENABLED='true')
        env.start();self.addCleanup(env.stop)
    def test_create_once(self):
        d=DB();g=G();token,payload=validate(FORM)
        self.assertEqual(create_request(d,USER,token,payload,lambda:g),'synced')
        self.assertEqual(create_request(d,USER,token,payload,lambda:g),'synced')
        self.assertEqual(len(g.posts),1)
        self.assertEqual(g.posts[0][2]['idList'],L)
        self.assertIn(TOKEN,g.posts[0][2]['desc'])
        self.assertEqual(d.row['card_id'],C)
    def test_ambiguous_never_repost(self):
        d=DB();g=G(True);token,payload=validate(FORM)
        self.assertEqual(create_request(d,USER,token,payload,lambda:g),'uncertain')
        self.assertEqual(create_request(d,USER,token,payload,lambda:g),'sending')
        self.assertEqual(len(g.posts),1)
    def test_attachment_validated_once(self):
        data=b'%PDF-1.4 example'
        file=SimpleNamespace(filename='../../Relevé.pdf',stream=io.BytesIO(data))
        attachment=validate_attachment(file)
        self.assertEqual(attachment['name'],'Releve.pdf')
        g=G();d=DB();token,payload=validate(FORM)
        self.assertEqual(create_request(d,USER,token,payload,lambda:g,attachment),'synced')
        self.assertEqual(g.upload,(C,B,'Releve.pdf','application/pdf',data))
        self.assertIsNone(d.row['attachment'])
        with self.assertRaises(ValueError):validate_attachment(SimpleNamespace(filename='fake.pdf',stream=io.BytesIO(b'<html>')))
    def test_actual_gateway_requests(self):
        import json
        from pymo_trello_workflow import Gateway,TrelloError
        from test_trello_pymo import MockOpener,board,column,card,L1,C as CID,ENV
        env=dict(ENV,TRELLO_BOARD_ID='abcdefgh')
        col=column(L1,'Manutentions : À faire')
        opener=MockOpener([{'id':CID},board(),[col],card(dateLastActivity='2026-12-21T11:00:00Z'),{'id':'d'*24}])
        g=Gateway(env,opener)
        g._write_json('POST','/cards',{'idList':L1,'name':'Test'})
        q=opener.requests[0][0]
        self.assertEqual(json.loads(q.data)['name'],'Test')
        self.assertNotIn('example-token',q.full_url)
        result=g.upload_client_attachment(CID,B,'preuve.pdf','application/pdf',b'%PDF-test')
        self.assertEqual(result,'d'*24)
        q=opener.requests[-1][0]
        self.assertIn(b'%PDF-test',q.data)
        self.assertTrue(q.full_url.endswith('/cards/'+CID+'/attachments'))
        with self.assertRaises(TrelloError):g._write_json('POST','/boards',{})
        with self.assertRaises(TrelloError):g.upload_client_attachment(CID,B,'../file.pdf','application/pdf',b'x')
    def test_auth_actual_guard(self):
        tree=ast.parse((ROOT/'esi_auth.py').read_text())
        node=next(n for n in ast.walk(tree) if isinstance(n,ast.FunctionDef) and n.name=='auth_before_request')
        node.decorator_list=[]
        user=dict(USER,actif=True,changement_obligatoire=False)
        def run(path):
            namespace={'AUTH_ENABLED':True,'request':SimpleNamespace(path=path,method='GET'),
                       'current_user':lambda:user,'g':SimpleNamespace(),'forbidden':lambda:'forbidden',
                       'redirect':lambda value:value}
            exec(compile(ast.Module(body=[node],type_ignores=[]),'<auth>','exec'),namespace)
            return namespace['auth_before_request']()
        self.assertIsNone(run('/client-pymo/demandes'))
        self.assertEqual(run('/accueil'),'/client-pymo')
        for path in ('/agent-pymo','/api/articles','/gestionnaire','/administrateur','/api/tickets','/constats'):
            self.assertEqual(run(path),'forbidden')
    def test_role_and_destination(self):
        self.assertFalse(can_create({'id':'x','profil':'DEMANDEUR'}))
        self.assertTrue(can_create(USER))
        for column in ('termine','en_cours','xxx'):
            with self.assertRaises(ValueError):validate(dict(FORM,column=column))
        with self.assertRaises(ValueError):validate(dict(FORM,title=''))
        with self.assertRaises(PermissionError):create_request(DB(),{'id':'x','profil':'DEMANDEUR'},*validate(FORM))
    def test_disabled_no_claim(self):
        d=DB()
        with patch.dict(os.environ,TRELLO_WRITE_ENABLED='false'):
            with self.assertRaises(Exception):create_request(d,USER,*validate(FORM))
        self.assertFalse(d.calls)
    def test_board_is_scoped(self):
        calls=[]
        def db(table,params):
            calls.append(params)
            return [dict(ROW,trello_column_key='a_faire'),dict(ROW,board_key='other',trello_column_key='a_faire')]
        cols=board_demands(db,'',{k:1 for k in COLUMNS},search_filter)
        self.assertEqual(len(cols),6);self.assertEqual(sum(len(x['cards']) for x in cols),1)
        self.assertTrue(all(c['board_key']=='eq.'+KEY for c in calls))
    def test_marker_removed(self):
        item=public_demand(dict(ROW,description='Consignes\n\n[ESI-PYMO:'+TOKEN+']'),KEY)
        self.assertEqual(item['description'],'Consignes')
    def test_kanban_and_form_render(self):
        env=Environment(loader=FileSystemLoader(ROOT/'templates'),autoescape=select_autoescape())
        env.globals['url_for']=lambda endpoint,**kw:'/'+endpoint
        t=env.get_template('client_pymo.html')
        g=SimpleNamespace(esi_user=SimpleNamespace(profil='CLIENT_PYMO'))
        columns=[dict(key=k,label=l,count=1,cards=[public_demand(ROW,KEY)],page=1,more=False) for k,l in COLUMNS.items()]
        html=t.render(view='demandes',mode='kanban',g=g,can_create=True,columns=columns,q='',pending=[],messages=[],unavailable=False,client_csrf='x')
        self.assertEqual(html.count('class="client-kanban-column"'),6)
        self.assertEqual(html.count('+ Ajouter une demande'),4)
        self.assertNotIn('tw-grip',html)
        html=t.render(view='nouvelle_demande',g=g,incoming={'a_faire':'À faire'},priorities={'normal':''},form_values={},request_id=TOKEN,csrf='token')
        self.assertIn('Créer la demande',html);self.assertIn('name="csrf" value="token"',html)
    def test_auth_restricts_client(self):
        s=(ROOT/'esi_auth.py').read_text()
        self.assertIn("if role == 'CLIENT_PYMO':",s)
        branch=s.split("if role == 'CLIENT_PYMO':",1)[1].split("if path == '/' and role",1)[0]
        self.assertIn("return forbidden()",branch)
        self.assertNotIn('/agent-pymo',branch)
        self.assertIn("request.endpoint != \"client_pymo.nouvelle_demande\"", (ROOT/'client_pymo.py').read_text())

if __name__=='__main__':unittest.main()
