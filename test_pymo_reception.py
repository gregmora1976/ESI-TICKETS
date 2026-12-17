"""Tests hors production du parcours Réception Agent PYMO."""
import unittest
from pymo_reception import arrival_info,pending_arrivals,selected_rows,pack_assignments

def make(tid='ARR-1',client='PYMO',status='En cours',got=0,planned=3,date='2026-12-17'):
    return dict(id=tid,module="Avis d'arrivée",status=status,dossier='100530',
                avisArrivee=dict(client=client,dossier_ref='100530',projet='Expo',date_reception_prevue=date,
                                 items=[dict(reference='ART-1',description='Table',quantite=planned,quantite_recue_totale=got,projet='Expo',
                                             esi_ids=['ESI-'+str(i+1) for i in range(planned)])]))

def unit(key,dossier='100530',prepacking='',offset=0,part=0):
    return dict(key=key,index=0,unit_offset=offset,part_index=part,dossier=dossier,prepacking=prepacking)

class ReceptionTests(unittest.TestCase):
    def test_list_filters_and_sort(self):
        rows=pending_arrivals([make('ARR-1',got=1),make('ARR-2',got=3),make('ARR-3',client='OTHER'),
            make('ARR-4',status='Annulé'),make('ARR-5',date='2026-12-16')],'2026-12-17')
        self.assertEqual([r['id'] for r in rows],['ARR-5','ARR-1'])
        self.assertEqual(rows[1]['remaining'],2)
    def test_partial(self):
        a=arrival_info(make(got=1))
        rows=selected_rows(a,[dict(index=0,quantite_recue=1,parts=1,projet='Expo')])
        self.assertEqual(rows[0]['received'],1)
        self.assertEqual(rows[0]['ids'][rows[0]['received']],'ESI-2')
    def test_duplicate_invalid_quantities(self):
        info=arrival_info(make(got=1))
        for qty in (0,-1,3,1.5,True):
            with self.assertRaises(ValueError): selected_rows(info,[dict(index=0,quantite_recue=qty,projet='Expo')])
        x=dict(index=0,quantite_recue=1,projet='Expo')
        with self.assertRaises(ValueError):selected_rows(info,[x,x])
    def test_wrong_client_and_module(self):
        self.assertIsNone(arrival_info(make(client='Autre')))
        t=make();t['module']='Mise en caisse';self.assertIsNone(arrival_info(t))
    def test_legacy_receptionnee(self):
        t=make();i=t['avisArrivee']['items'][0];i.pop('quantite_recue_totale');i['receptionne']=True
        self.assertEqual(arrival_info(t)['remaining'],0)
    def test_snapshot_changes(self):
        self.assertNotEqual(arrival_info(make(got=0))['version'],arrival_info(make(got=1))['version'])
    def test_existing_pp_and_new(self):
        units=[unit('0:0:0',prepacking='100530-001'),unit('0:1:0',offset=1)]
        self.assertEqual(pack_assignments(units,['Carton'],[dict(key='0:1:0',group=0)]),[dict(index=0,unit_offset=1,part_index=0,colis_index=0)])
        self.assertEqual(pack_assignments(units[:1],[],[]),[])
    def test_multi_dossier(self):
        units=[unit('0:0:0'),unit('0:1:0','100531',offset=1)]
        with self.assertRaises(ValueError):pack_assignments(units,['Carton'],[dict(key='0:0:0',group=0),dict(key='0:1:0',group=0)])
        self.assertEqual(len(pack_assignments(units,['Carton','Softpack'],[dict(key='0:0:0',group=0),dict(key='0:1:0',group=1)])),2)
    def test_type_and_unused_group(self):
        units=[unit('0:0:0'),unit('0:1:0',offset=1)]
        with self.assertRaises(ValueError): pack_assignments(units,['Autre'],[dict(key='0:0:0',group=0),dict(key='0:1:0',group=0)])
        with self.assertRaises(ValueError): pack_assignments(units,['Carton','Softpack'],[dict(key='0:0:0',group=0),dict(key='0:1:0',group=0)])
    def test_part_assignment(self):
        units=[unit('0:0:1',part=1),unit('0:0:2',part=2)]
        a=pack_assignments(units,['Carton'],[dict(key='0:0:1',group=0),dict(key='0:0:2',group=0)])
        self.assertEqual([x['part_index'] for x in a],[1,2])
    def test_reject_unknown_key_and_existing_reassignment(self):
        units=[unit('1',prepacking='PP'),unit('2')]
        for key in ('1','3'):
            with self.assertRaises(ValueError):pack_assignments(units,['Carton'],[dict(key=key,group=0)])

if __name__=='__main__': unittest.main()
