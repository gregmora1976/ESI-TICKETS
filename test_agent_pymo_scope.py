import unittest
from pymo_scope import is_pymo,matches_ticket,ticket_summary,agenda_key,valid_date,counts

class PymoScopeTests(unittest.TestCase):
    def arrival(self,client='PYMO',status='Demande créée',date='2026-12-17',items=None):
        return {'id':'ARR-1','module':"Avis d'arrivée",'dossier':'100530','preteur':'Un expéditeur',
                'status':status,'avisArrivee':{'client':client,'date_reception_prevue':date,'items':items or [{'quantite':3}]}}
    def test_strict_client(self):
        for x in ('PYMO','pymo',' PYMO '): self.assertTrue(is_pymo(x))
        for x in ('PYMO bis','Autre PYMO','',None,'PYM0'): self.assertFalse(is_pymo(x))
    def test_nested_client_priority(self):
        t=self.arrival('Autre client');t['preteur']='PYMO'
        self.assertFalse(matches_ticket(t));self.assertIsNone(ticket_summary(t,'2026-12-16'))
        self.assertTrue(matches_ticket(self.arrival()))
    def test_dates(self):
        self.assertEqual(valid_date('17/12/2026'),'2026-12-17')
        self.assertEqual(valid_date('31/02/2026'),'')
    def test_future_and_overdue(self):
        self.assertEqual(ticket_summary(self.arrival(),'2026-12-16')['label'],'À venir')
        self.assertEqual(ticket_summary(self.arrival(date='2026-12-12'),'2026-12-16')['label'],'En retard')
    def test_partial_remains_visible(self):
        s=ticket_summary(self.arrival(status='Terminé',items=[{'quantite':3,'quantite_recue_totale':1}]),'2026-12-16')
        self.assertFalse(s['complete']);self.assertEqual((s['total'],s['received']),(3,1))
    def test_received_and_cancelled(self):
        self.assertTrue(ticket_summary(self.arrival(items=[{'quantite':3,'quantite_recue_totale':3}]),'2026-12-16')['complete'])
        self.assertTrue(ticket_summary(self.arrival(status='Annulé'),'2026-12-16')['complete'])
    def test_pickup_legacy(self):
        t={'id':'ENL-1','module':'Demande d’enlèvement','enlevement':{'client':'pymo','date_enlevement':'17/12/2026','numero_dossier':'100530'}}
        s=ticket_summary(t,'2026-12-16');self.assertEqual(s['kind'],'pickup');self.assertEqual(s['date'],'2026-12-17')
    def test_price_never_projected(self):
        t=self.arrival();t['prixDevis']='1234';t['avisArrivee']['prix']='999'
        self.assertNotIn('prix',str(ticket_summary(t,'2026-12-16')).lower())
    def test_unscheduled_last(self):
        a=ticket_summary(self.arrival(date=''),'2026-12-16')
        b=ticket_summary(self.arrival(),'2026-12-16')
        self.assertLess(agenda_key(b),agenda_key(a))
if __name__=='__main__':unittest.main()
