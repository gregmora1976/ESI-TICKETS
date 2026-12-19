import json
import unittest
from urllib.error import HTTPError
from io import BytesIO
from trello_pymo import ReadOnlyTrello, TrelloError, configuration, project_card, normalized

B='a'*24
L1='b'*24
L2='c'*24
L3='d'*24
L4='e'*24
L5='f'*24
L6='1'*24
L7='2'*24
L8='3'*24
C='4'*24
ENV={'TRELLO_API_KEY':'example-key', 'TRELLO_API_TOKEN':'example-token', 'TRELLO_BOARD_ID':'abcdefgh', 'TRELLO_ENABLED':'false'}

class MockResponse(BytesIO):
    def __init__(self, value): super().__init__(json.dumps(value).encode())

class MockOpener:
    def __init__(self, results): self.results=list(results); self.requests=[]
    def open(self, request, timeout):
        self.requests.append((request,timeout))
        result=self.results.pop(0)
        if isinstance(result,Exception): raise result
        return MockResponse(result)

def board(**extras): return dict(id=B,name='PYMO',closed=False,shortLink='abcdefgh',**extras)
def column(i,n): return dict(id=i,name=n,closed=False,idBoard=B)
def card(i=C,**extras):
    obj=dict(id=i,idBoard=B,idList=L1,closed=False,name='USA_999901 : constat',desc='DIV 999902',shortLink='AbCd1234',due='2026-12-17T10:00:00Z',badges={'attachments':2},labels=[{'name':'Priorité'}]); obj.update(extras);return obj

def http_error(code): return HTTPError('https://api.trello.com/1/boards/abcdefgh',code,'NEVER DISPLAY example-token',{},BytesIO(b'private payload'))

class TrelloTests(unittest.TestCase):
    def test_config_uses_presence_not_values(self):
        self.assertEqual(configuration(ENV),{'TRELLO_API_KEY':True,'TRELLO_API_TOKEN':True,'TRELLO_BOARD_ID':True,'TRELLO_API_SECRET':False})
    def test_missing_and_invalid_ids(self):
        with self.assertRaisesRegex(TrelloError,'TRELLO_API_TOKEN'): ReadOnlyTrello({})
        with self.assertRaisesRegex(TrelloError,'TRELLO_BOARD_ID'): ReadOnlyTrello(dict(ENV,TRELLO_BOARD_ID='https://bad.example'))
    def test_exact_column_normalization(self):
        self.assertEqual(normalized('MANUTENTIONS : EN COURS…'),'manutentions en cours')
        self.assertEqual(normalized('DÉPART - ENLÈVEMENT CLIENT/ FOURNISSEUR - DHL'),'depart enlevement client fournisseur dhl')
    def test_readonly_and_excludes_history_consigne_unknown(self):
        lists=[column(L1,'Manutentions : à faire'),column(L2,'Manutentions : en cours...'),column(L3,'MANUTENTIONS : TERMINÉES'),column(L4,'ÉTIQUETTES À CHANGER'),column(L5,'DÉPART - ENLÈVEMENT CLIENT/ FOURNISSEUR - DHL'),column(L6,"AVIS D'ARRIVÉE"),column(L7,'Consignes générales'),column(L8,'Autre')]
        opener=MockOpener([board(),lists,[card(),card('5'*24,idBoard='9'*24),card('6'*24,idList=L2),card('7'*24,closed=True)],[],[],[],[]])
        preview=ReadOnlyTrello(ENV,opener).preview()
        self.assertEqual(preview['count'],1);self.assertEqual(preview['excluded'],2);self.assertEqual(preview['unknown'],1);self.assertEqual(preview['errors'],0);self.assertFalse(preview['missing'])
        self.assertEqual(len(opener.requests),7)
        for req, timeout in opener.requests:
            self.assertEqual(req.get_method(),'GET');self.assertTrue(req.full_url.startswith('https://api.trello.com/1/'))
            self.assertNotIn('example-token',req.full_url);self.assertIn('example-token',req.get_header('Authorization'));self.assertLessEqual(timeout,4)
            self.assertNotIn('/lists/'+L3+'/cards',req.full_url);self.assertNotIn('/lists/'+L7+'/cards',req.full_url);self.assertNotIn('/lists/'+L8+'/cards',req.full_url)
        item=preview['lists'][0]['cards'][0];self.assertEqual(item['references'],['USA_999901','DIV_999902']);self.assertEqual(item['attachments'],2);self.assertEqual(item['date'],'17/12/2026 11:00')
    def test_board_identity_guard(self):
        obj=board();obj['name']='Autre client';opener=MockOpener([obj])
        with self.assertRaisesRegex(TrelloError,'Aucun contenu lu'): ReadOnlyTrello(ENV,opener).preview()
        self.assertEqual(len(opener.requests),1)
    def test_partial_and_sanitized_http_error(self):
        opener=MockOpener([board(),[column(L1,'MANUTENTIONS : A FAIRE')],http_error(429)])
        preview=ReadOnlyTrello(ENV,opener).preview();self.assertEqual(preview['errors'],1);self.assertIn('Limite',preview['lists'][0]['error']);self.assertNotIn('example-token',str(preview));self.assertTrue(preview['missing'])
        with self.assertRaisesRegex(TrelloError,'Authentification') as error: ReadOnlyTrello(ENV,MockOpener([http_error(401)])).preview()
        self.assertNotIn('example-token',str(error.exception))
    def test_no_arbitrary_links_or_guessed_dates(self):
        item=project_card(card(shortLink='javascript:alert(1)',due='2026-12-17',name='Demain',desc=''))
        self.assertEqual(item['url'],'');self.assertEqual(item['date'],'');self.assertEqual(item['references'],[])
    def test_duplicate_and_unknown_columns_do_not_trigger_requests(self):
        opener=MockOpener([board(),[column(L1,'Manutentions : à faire'),column(L2,'Manutentions : à faire'),column(L8,'Manutentions : à faire - autre')],[]])
        preview=ReadOnlyTrello(ENV,opener).preview();self.assertEqual(len(opener.requests),3);self.assertEqual(preview['errors'],1);self.assertEqual(preview['unknown'],1)
    def test_preview_limit(self):
        cards=[card(f'{i:024x}') for i in range(60)]
        preview=ReadOnlyTrello(ENV,MockOpener([board(),[column(L1,'Manutentions : à faire')],cards])).preview()
        self.assertEqual(preview['count'],60);self.assertEqual(len(preview['lists'][0]['cards']),50)

if __name__=='__main__': unittest.main()
