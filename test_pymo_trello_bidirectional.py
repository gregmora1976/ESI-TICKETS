import os, unittest
from unittest.mock import patch as mockpatch
from urllib.parse import urlparse, parse_qs
from pymo_trello_workflow import (Gateway, TrelloError, COLUMN_KEYS, PAGE_SIZE, reconcile_record,
    reconcile, move_column, webhook_event, sync_entry, TABLE)
from test_trello_pymo import MockOpener, board, column, card, B,L1,L2,L3,L4,L5,L6,L7,C
from test_pymo_trello_workflow import TEST_ENV, FakeDB

TIME='2026-12-21T19:00:00Z'
COLS=[column(L1,'Manutentions : à faire'),column(L2,'Manutentions : en cours'),
      column(L3,'Manutentions : terminées'),column(L4,'Étiquettes à changer'),
      column(L5,'Départ - enlèvement client / fournisseur - DHL'),column(L6,"Avis d’arrivée")]

class CaptureDB(FakeDB):
    def __call__(self,method,table,query='',payload=None,prefer=None,timeout=None):
        if table=='rpc/esi_pymo_trello_reconcile':
            self.calls.append((method,table,query,payload))
            return len(payload['p_cards'])
        return super().__call__(method,table,query,payload,prefer,timeout)

class SyncTests(unittest.TestCase):
    def setUp(self):
        p=mockpatch.dict(os.environ,TEST_ENV,clear=True);p.start();self.addCleanup(p.stop)
        self.db=CaptureDB()
        self.db.entry=dict(reconcile_record(card(dateLastActivity=TIME,pos=10),COLS[0],B,'abcdefgh'),
                           revision=0,sync_state='synced',synced_list_id=L1,ticket_no=1)
    def test_paginated_history_no_write(self):
        raw=[card(f'{i:024x}',idList=L3,dateLastActivity=TIME,pos=i) for i in range(1000,1000+PAGE_SIZE)]
        first=MockOpener([board(),COLS,raw])
        _,items,cursor,n=Gateway(TEST_ENV,first).read_page()
        self.assertEqual(len(items),PAGE_SIZE);self.assertEqual(n,PAGE_SIZE)
        self.assertTrue(all(x['status']=='termine' for x in items))
        self.assertEqual(cursor,raw[0]['id'])
        second=MockOpener([board(),COLS,[card('0'*23+'1',idList=L2,dateLastActivity=TIME,pos=2)]])
        _,items,cursor2,n2=Gateway(TEST_ENV,second).read_page(cursor)
        self.assertEqual(items[0]['status'],'en_cours');self.assertIsNone(cursor2);self.assertEqual(n2,1)
        self.assertEqual(parse_qs(urlparse(second.requests[-1][0].full_url).query)['before'],[cursor])
        self.assertTrue(all(req.get_method()=='GET' for req,_ in first.requests+second.requests))
    def test_pagination_refuses_repeat(self):
        raw=[card(C,dateLastActivity=TIME)]
        with self.assertRaises(TrelloError):Gateway(TEST_ENV,MockOpener([board(),COLS,raw])).read_page(C)
    def test_exact_board_and_columns(self):
        with self.assertRaises(TrelloError):Gateway(TEST_ENV,MockOpener([board(),COLS[:5]])).read_page()
    def test_external_change_reaches_reconcile(self):
        class G:
            def read_one(self,cid,bid):
                x=card(idList=L3,dateLastActivity=TIME,pos=1)
                return x,reconcile_record(x,COLS[2],bid,'abcdefgh')
        webhook_event(self.db,{'action':{'type':'updateCard','data':{'card':{'id':C}}},'model':{'id':B}},G)
        calls=[c for c in self.db.calls if c[1]=='rpc/esi_pymo_trello_reconcile']
        self.assertEqual(calls[-1][3]['p_cards'][0]['status'],'termine')
    def test_reverse_and_categories(self):
        self.db.entry.update(status='termine',trello_column_key='termine',synced_list_id=L3)
        row=move_column(self.db,C,'termine',0,'depart','Agent')
        self.assertEqual(row['status'],'a_faire');self.assertEqual(row['trello_column_key'],'depart')
        self.assertEqual(row['sync_state'],'pending')
    def test_pending_blocks_concurrent_move(self):
        move_column(self.db,C,'a_faire',0,'en_cours','Agent')
        with self.assertRaises(TrelloError):move_column(self.db,C,'en_cours',1,'termine','Autre')
    def test_remote_moves_conflict_no_put(self):
        row=move_column(self.db,C,'a_faire',0,'en_cours','Agent')
        opener=MockOpener([board(),COLS,card(idList=L3,dateLastActivity=TIME)])
        with self.assertRaises(TrelloError):Gateway(TEST_ENV,opener).move(row)
        self.assertTrue(all(req.get_method()=='GET' for req,_ in opener.requests))
    def test_board_verified_outbound(self):
        row=move_column(self.db,C,'a_faire',0,'en_cours','Agent')
        response=dict(id=C,idList=L2,dateLastActivity=TIME,pos=33)
        opener=MockOpener([board(),COLS,card(idList=L1,dateLastActivity=TIME),response])
        g=Gateway(TEST_ENV,opener);self.assertEqual(g.move(row),L2)
        self.assertEqual(g.last_move_position,33)
        self.assertEqual([r.get_method() for r,_ in opener.requests],['GET','GET','GET','PUT'])
    def test_readonly_no_local_pending(self):
        with mockpatch.dict(os.environ,{'TRELLO_WRITE_ENABLED':'false'}):
            with self.assertRaises(TrelloError):move_column(self.db,C,'a_faire',0,'termine','Agent')
        self.assertEqual(self.db.entry['status'],'a_faire')
if __name__=='__main__':unittest.main()
