import ast
import re
import unittest
from pathlib import Path
from pymo_scope import clean,is_pymo,norm
from pymo_reception import arrival_info,pack_assignments
from test_pymo_reception import make

def load_adapter(rows):
    tree=ast.parse(Path(__file__).with_name('agent_pymo.py').read_text())
    fn=next(n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name=='prepare_arrival')
    def assert_dossier(d,allow_new=False):
        if any(not is_pymo(r['client']) for r in rows if r['dossier']==d): raise ValueError('Hors PYMO')
        return [r for r in rows if r['dossier']==d]
    def meta(row):
        return dict(parent_esi=row.get('parent_esi',''),partie_index=row.get('partie_index',0))
    def existing(ids,d,strict_dossier=False):
        by_id={r['esi_id']:r for r in rows if r['dossier']==d}
        refs={r['reference']:r['esi_id'] for r in by_id.values() if r['categorie_metier']=='PRE-PACKING'}
        mapping={i:by_id[i].get('dernier_colis') for i in ids if by_id.get(i,{}).get('dernier_colis') in refs}
        return dict(colis_by_esi=mapping,colis_esi_by_ref={v:refs[v] for v in mapping.values()})
    env=dict(clean=clean,is_pymo=is_pymo,norm=norm,re=re,assert_pymo_dossier=assert_dossier,public_article=lambda r:r,
             general_reception=lambda:False,ns=lambda:{'_article_part_meta':meta,'_existing_prepacking_assignment':existing,'_article_row_to_public':lambda r:r})
    exec(compile(ast.Module(body=[fn],type_ignores=[]),'agent_pymo.py','exec'),env)
    return env['prepare_arrival']

def article(esi,**kwargs):
    return dict(dict(esi_id=esi,dossier='100530',client='PYMO',categorie_metier='ARTICLE',reference='REF'),**kwargs)

class AdapterTests(unittest.TestCase):
    def plan(self,rows,qty=1,parts=1,got=0):
        ticket=make(got=got,planned=3 if got else qty);info=arrival_info(ticket)
        return load_adapter(rows)(ticket,info,dict(version=info['version'],items=[dict(index=0,quantite_recue=qty,parts=parts,projet='Expo')]))
    def test_partial_uses_correct_esi(self):
        items,units,parts,token=self.plan([article('ESI-1'),article('ESI-2'),article('ESI-3')],got=1)
        self.assertEqual(units[0]['esi_id'],'ESI-2')
        self.assertEqual(items[0]['quantite_recue'],1)
        self.assertEqual(parts,[])
    def test_existing_pp_reused(self):
        rows=[article('ESI-1',dernier_colis='100530-001'),article('ESI-9',categorie_metier='PRE-PACKING',reference='100530-001')]
        _,units,_,_=self.plan(rows)
        self.assertEqual(units[0]['prepacking'],'100530-001')
        self.assertEqual(pack_assignments(units,[],[]),[])
    def test_existing_parts_preserved(self):
        rows=[article('ESI-1'),article('ESI-10',parent_esi='ESI-1',partie_index=1),article('ESI-11',parent_esi='ESI-1',partie_index=2)]
        _,units,parts,_=self.plan(rows)
        self.assertEqual([u['esi_id'] for u in units],['ESI-10','ESI-11'])
        self.assertEqual(parts,[dict(index=0,unit_offset=0,total_parts=2)])
    def test_new_parts(self):
        _,units,parts,_=self.plan([article('ESI-1')],parts=2)
        self.assertEqual([u['key'] for u in units],['0:0:1','0:0:2'])
        self.assertEqual(parts[0]['total_parts'],2)
    def test_existing_other_client_refused(self):
        with self.assertRaises(ValueError):self.plan([article('ESI-1',client='OTHER')])
    def test_missing_esi_with_reference_refused(self):
        with self.assertRaises(ValueError):self.plan([])
    def test_legacy_missing_ids_preparation_no_creation(self):
        ticket=make();ticket['avisArrivee']['items'][0]['esi_ids']=[]
        info=arrival_info(ticket);_,units,_,_=load_adapter([])(ticket,info,dict(version=info['version'],items=[dict(index=0,quantite_recue=1,parts=1,projet='Expo')]))
        self.assertEqual(units[0]['esi_id'],'')
    def test_changed_version_rejected(self):
        ticket=make();info=arrival_info(ticket)
        with self.assertRaises(ValueError):load_adapter([])(ticket,info,dict(version='ancienne',items=[]))

if __name__=='__main__': unittest.main()
