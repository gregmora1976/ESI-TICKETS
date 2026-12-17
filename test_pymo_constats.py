import unittest
from pymo_constats import physical_receipts, receipt_queue

def ticket(ref='RAR-1',tid='ARR-1',client='PYMO',date='2026-12-17T09:00:00+01:00',ids=('ESI-1','ESI-2'),module="Avis d'arrivée"):
    rec=dict(reference=ref,receptionnee=True,receptionnee_le=date,numero_dossier='100530',lieu_stockage='Louvres',
             items=[dict(dossier='100530',description='Table',reference='REF',esi_ids=list(ids))])
    data=dict(client=client,dossier_ref='100530',projet='Expo',items=[dict(esi_ids=['ESI-99'])])
    t=dict(id=tid,module=module,status='En cours',dossier='100530')
    if module=="Avis d'arrivée": t.update(avisArrivee=data,receptionsAvisArrivee=[rec])
    else: t.update(enlevement=dict(data,bons_livraison=[rec]))
    return t

def article(esi,**kw):
    return dict(dict(esi_id=esi,dossier='100530',client='PYMO',categorie_metier='ARTICLE',reference='REF',description='Table'),**kw)

def report(esi,**kw):
    return dict(dict(id='constat-1',target_esi=esi,client='PYMO',dossier='100530',created_at='2026-12-17T10:00:00+01:00',statut='Terminé',owner_id='a'),**kw)

class TestReceipts(unittest.TestCase):
    def queue(self,tickets,reports=(),articles=None):
        if articles is None: articles={e:article(e) for e in ('ESI-1','ESI-2','ESI-3')}
        return receipt_queue(physical_receipts(tickets),articles,list(reports),'a')
    def test_partial_and_non_pymo(self):
        other=ticket(tid='ARR-2',client='Autre')
        cancelled=ticket(tid='ARR-3');cancelled['status']='Annulé'
        rows=self.queue([ticket(),other,cancelled])
        self.assertEqual(len(rows),1)
        self.assertEqual(rows[0]['pending'],2)
        self.assertNotIn('ESI-99',rows[0]['elements'])
    def test_reception_annulee_exclue(self):
        t=ticket();t['receptionsAvisArriveeAnnulees']=[dict(reference='RAR-1')]
        self.assertEqual(physical_receipts([t]),[])
    def test_premier_constat_termine(self):
        r=self.queue([ticket()],[report('ESI-1')])[0]
        self.assertEqual((r['done'],r['pending']),(1,1))
    def test_reception_totalement_constatee(self):
        r=self.queue([ticket()],[report('ESI-1'),report('ESI-2')])[0]
        self.assertEqual((r['done'],r['pending'],r['ongoing'],r['unavailable']),(2,0,0,0))
    def test_ancien_constat_avant_reception(self):
        r=self.queue([ticket()],[report('ESI-1',created_at='2026-12-16T10:00:00+01:00')])[0]
        self.assertEqual(r['pending'],2)
    def test_prepacking_members(self):
        r=self.queue([ticket()],[report('ESI-77',member_esi_ids=['ESI-1','ESI-2'])])[0]
        self.assertEqual(r['done'],2)
    def test_draft_owner(self):
        r=self.queue([ticket()],[report('ESI-1',statut='En cours'),report('ESI-2',id='constat-2',statut='En cours',owner_id='b')])[0]
        self.assertEqual(r['ongoing'],2)
        self.assertEqual(r['items'][0]['resume_id'],'constat-1')
        self.assertNotIn('resume_id',r['items'][1])
    def test_reception_repetee(self):
        t1=ticket(ids=['ESI-1']);t2=ticket(ref='RAR-2',tid='ARR-2',date='2026-12-17T11:00:00+01:00',ids=['ESI-1'])
        rows=self.queue([t1,t2],[report('ESI-1')])
        self.assertEqual((rows[0]['ref'],rows[0]['pending'],rows[1]['done']),('RAR-2',1,1))
        rows=self.queue([t1,t2],[report('ESI-1',reception_ticket_id='ARR-1',reception_ref='RAR-1',created_at='2026-12-17T12:00:00+01:00')])
        self.assertEqual((rows[0]['pending'],rows[1]['done']),(1,1))
    def test_wrong_dossier_client_stale_or_out(self):
        for overrides in [dict(client='Autre'),dict(dossier='Autre'),dict(statut_logistique='Sorti'),dict(derniere_reception_ref='RAR-2')]:
            r=self.queue([ticket(ids=['ESI-1'])],articles={'ESI-1':article('ESI-1',**overrides)})[0]
            self.assertEqual(r['unavailable'],1)
        r=self.queue([ticket(ids=['ESI-1'])],articles={})[0]
        self.assertEqual(r['unavailable'],1)
    def test_reception_bon_enlevement(self):
        rows=self.queue([ticket(module="Demande d'enlèvement")])
        self.assertEqual(rows[0]['pending'],2)
    def test_multiple_dossiers(self):
        t=ticket();t['receptionsAvisArrivee'][0]['items']=[dict(dossier='100530',esi_ids=['ESI-1']),dict(dossier='100531',esi_ids=['ESI-2'])]
        r=self.queue([t],articles={'ESI-1':article('ESI-1'),'ESI-2':article('ESI-2',dossier='100531')})[0]
        self.assertEqual(r['pending'],2)
        self.assertEqual(r['items'][1]['dossier'],'100531')

if __name__=='__main__': unittest.main()
