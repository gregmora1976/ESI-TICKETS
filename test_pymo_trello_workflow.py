import base64, hashlib, hmac, os, unittest
from unittest.mock import patch as mockpatch
from urllib.parse import parse_qs
from pymo_trello_workflow import (Gateway, TrelloError, classify, record, verify_hook, callback_url,
    transition, sync_entry, qualified, webhook_event, ingest, get_entry, TABLE, HOOK_TABLE)
from test_trello_pymo import MockOpener, board, column, card, B,L1,L2,L3,L4,C,ENV

TEST_ENV=dict(ENV,TRELLO_ENABLED='true',TRELLO_WRITE_ENABLED='true',TRELLO_WEBHOOK_URL='https://example.test/agent-pymo/trello/webhook',TRELLO_API_SECRET='example-secret')

class FakeDB:
    def __init__(self):self.entry=None;self.calls=[];self.hook={'board_id':B,'registration_state':'active'}
    def __call__(self,method,table,query='',payload=None,prefer=None,timeout=None):
        self.calls.append((method,table,query,payload))
        if table==HOOK_TABLE:return [self.hook] if self.hook else []
        if table=='rpc/esi_pymo_trello_intake':
            for row in payload['p_cards']:
                if self.entry is None:self.entry=dict(row,status='a_faire',revision=0,sync_state='none',agent_name='',synced_list_id=None,ticket_no=1)
                else:
                    for k in ('title','description','labels','priority','observed_list_id','due_at','card_url','references_detected','attachment_count'):self.entry[k]=row[k]
            return 1
        if table!=TABLE:raise AssertionError(table)
        q=parse_qs(query)
        for k,ops in q.items():
            if k in ('select','limit'):continue
            v=ops[0];op,val=v.split('.',1)
            if not self.entry:return []
            have=str(self.entry.get(k))
            if (op=='eq' and have!=val) or (op=='neq' and have==val):return []
        if method=='GET':return [dict(self.entry)] if self.entry else []
        if method=='PATCH':self.entry.update(payload);return [dict(self.entry)]
        raise AssertionError(method)

class WorkTests(unittest.TestCase):
    def setUp(self):
        self.patcher=mockpatch.dict(os.environ,TEST_ENV,clear=True);self.patcher.start();self.addCleanup(self.patcher.stop)
        self.db=FakeDB();self.item=record(card(desc='Inventaire',name='USA_999901 : Inventaire',labels=[{'name':'URGENT'},{'name':'IMPORTANT'}]),column(L1,'Manutentions : à faire'),B,'abcdefgh');ingest(self.db,[self.item])
    def test_read_only_transition_and_write_guards(self):
        with mockpatch.dict(os.environ, {'TRELLO_WRITE_ENABLED':'false'}):
            r=transition(self.db,C,'a_faire',0,'Agent')
            self.assertEqual(r['sync_state'],'none')
            self.assertEqual(r['status'],'en_cours')
            opener=MockOpener([])
            g=Gateway(TEST_ENV,opener)
            for call in (lambda: g.move(r),lambda: g.register(B,callback_url()),lambda: g._write('PUT','/cards/'+C,{}),lambda: sync_entry(self.db,C)):
                with self.assertRaises(TrelloError):call()
            self.assertEqual(opener.requests,[])
            self.assertEqual(self.db.entry['status'],'en_cours')
    def test_records_are_qualified_and_urgent(self):
        self.assertEqual(self.item['priority'],2);self.assertEqual(self.item['kind'],'Inventaire');self.assertEqual(self.item['board_key'],'abcdefgh')
        self.assertEqual(classify("Avis d'arrivée",'Nouvelle carte',''),'Réception');self.assertEqual(classify('Manutentions : à faire','constat et emballage',''),'À qualifier')
    def test_idempotent_intake_preserves_status(self):
        r=transition(self.db,C,'a_faire',0,'Agent');self.assertEqual(r['status'],'en_cours')
        ingest(self.db,[dict(self.item,title='Autre titre',kind='Autre')]);self.assertEqual(self.db.entry['status'],'en_cours');self.assertEqual(self.db.entry['revision'],1);self.assertEqual(self.db.entry['ticket_no'],1);self.assertEqual(self.db.entry['kind'],'Inventaire')
    def test_transition_compare_and_swap(self):
        transition(self.db,C,'a_faire',0,'Agent')
        with self.assertRaises(TrelloError):transition(self.db,C,'a_faire',0,'Autre')
        with self.assertRaises(TrelloError):transition(self.db,C,'termine',1,'Autre')
    def test_failed_outbound_keeps_esi_status(self):
        transition(self.db,C,'a_faire',0,'Agent')
        class Fail:
            def move(self,row):raise TrelloError('network')
        self.assertFalse(sync_entry(self.db,C,Fail));self.assertEqual(self.db.entry['status'],'en_cours');self.assertEqual(self.db.entry['sync_state'],'error')
        class OK:
            def move(self,row):return L2
        self.assertTrue(sync_entry(self.db,C,OK));self.assertEqual(self.db.entry['synced_list_id'],L2);self.assertEqual(self.db.entry['sync_state'],'synced')
    def test_qualification_requires_current_revision(self):
        qualified(self.db,C,'Constat',0);self.assertEqual(self.db.entry['kind'],'Constat')
        with self.assertRaises(TrelloError):qualified(self.db,C,'Colisage',0)
    def test_signature(self):
        body=b'{"model":{}}';signature=base64.b64encode(hmac.new(b'example-secret',body+callback_url().encode(),hashlib.sha1).digest()).decode()
        self.assertTrue(verify_hook(body,signature));self.assertFalse(verify_hook(body+b' ',signature));self.assertFalse(verify_hook(body,'é'));self.assertFalse(verify_hook(body,signature,dict(TEST_ENV,TRELLO_WEBHOOK_URL='https://wrong.test/agent-pymo/trello/webhook')))
    def test_webhook_move_never_changes_esi_status(self):
        e={'action':{'type':'updateCard','data':{'card':{'id':C}}},'model':{'id':B}}
        class FakeGateway:
            def read_one(self,cid,bid):return card(idList=L3),None
        webhook_event(self.db,e,FakeGateway);self.assertEqual(self.db.entry['status'],'a_faire');self.assertEqual(self.db.entry['observed_list_id'],L3)
    def test_webhook_ignores_invalid_ids_and_unhandled_events(self):
        class Never:
            def __init__(self):raise AssertionError('must not fetch')
        webhook_event(self.db,{'action':{'type':'deleteCard','data':{'card':{'id':C}}},'model':{'id':B}},Never)
        webhook_event(self.db,{'action':{'type':'createCard','data':{'card':{'id':'bad'}}},'model':{'id':B}},Never)
    def test_move_to_completed_only_one_put(self):
        source=column(L1,'Manutentions : à faire');dest=column(L3,'MANUTENTIONS : TERMINÉES')
        opener=MockOpener([board(),[source,dest],card(),dict(id=C,idList=L3)])
        g=Gateway(TEST_ENV,opener);self.assertEqual(g.move(dict(self.db.entry,status='termine')),L3)
        methods=[req.get_method() for req,_ in opener.requests];self.assertEqual(methods,['GET','GET','GET','PUT']);self.assertIn(L3,opener.requests[-1][0].data.decode())
    def test_move_idempotent_when_already_there(self):
        opener=MockOpener([board(),[column(L3,'MANUTENTIONS : TERMINÉES')],card(idList=L3)])
        self.assertEqual(Gateway(TEST_ENV,opener).move(dict(self.db.entry,status='termine')),L3);self.assertTrue(all(req.get_method()=='GET' for req,_ in opener.requests))
    def test_move_disallows_duplicate_targets(self):
        opener=MockOpener([board(),[column(L2,'Manutentions : en cours'),column(L3,'Manutentions : en cours')]])
        with self.assertRaises(TrelloError):Gateway(TEST_ENV,opener).move(dict(self.db.entry,status='en_cours'))
    def test_active_import_no_history(self):
        opener=MockOpener([board(),[column(L1,'Manutentions : à faire'),column(L3,'Manutentions : terminées'),column(L4,'Consignes générales')],[card()]])
        bid,items,errors=Gateway(TEST_ENV,opener).read_active();self.assertEqual(bid,B);self.assertEqual(len(items),1);self.assertFalse(errors);self.assertEqual(len(opener.requests),3)
if __name__=='__main__':unittest.main()
