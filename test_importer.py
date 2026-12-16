from importer import *
class Mock:
 def __init__(self):
  self.report=[]; self.photos=[]; self.objects={}; self.writes=0
  self.article={'esi_id':TARGET,'reference':INVENTORY,'description':'CRI 044 CHAISE EZE','client':'PYMO','dossier':'DOSSIER-TEST','type_objet':'PRODUIT','raw_json':{}}
 def check_bucket(self): pass
 def db(self,method,table,filters=None,payload=None):
  if method=='GET':
   if table=='articles': return [self.article]
   if table=='utilisateurs_esi': return [{'id':'admin-test','nom':'Test','prenom':'Admin','profil':'ADMIN'}]
   if table=='esi_constats': return [dict(x) for x in self.report]
   if table=='esi_constat_photos': return [dict(x) for x in self.photos]
  self.writes+=1
  if method=='POST' and table=='esi_constats': self.report.extend(dict(x) for x in payload)
  elif method=='POST' and table=='esi_constat_photos': self.photos.extend(dict(x) for x in payload)
  elif method=='PATCH' and table=='esi_constats': self.report[0].update(payload)
  else: raise AssertionError((method,table))
  return []
 def upload(self,path,raw,mime):
  if path in self.objects: assert self.objects[path]==raw
  else: self.objects[path]=raw
def failing(f):
 try: f()
 except RuntimeError: return
 raise AssertionError('Expected validation failure')
m=load_manifest(); api=Mock()
plan0=plan(api,m,'test@example.org')
assert not api.writes and not api.objects
apply(api,m,plan0)
assert len(api.report)==1 and api.report[0]['statut']=='Terminé' and len(api.photos)==16 and len(api.objects)==48 and all(not x.endswith("/source.pdf") for x in api.objects)
assert all(x['constat_id']==api.report[0]['id'] for x in api.photos)
n=api.writes
apply(api,m,plan(api,m,'test@example.org'))
assert api.writes==n and len(api.photos)==16
api2=Mock(); api2.article['reference']='mauvaise'; failing(lambda: plan(api2,m,'test@example.org')); assert not api2.writes
api3=Mock(); api3.report=[{'id':'other','titre':'CRI 044 CHAISE EZE','created_at':'2026-11-23T12:00:00+01:00'}]
# Mock must mimic the ID filtering for this particular duplicate case.
old=api3.db
api3.db=lambda method,table,filters=None,payload=None: [] if method=='GET' and table=='esi_constats' and 'id' in (filters or {}) else old(method,table,filters,payload)
failing(lambda:plan(api3,m,'test@example.org'));assert not api3.writes
api4=Mock()
p=plan(api4,m,'test@example.org');api4.report=[p[0].copy()];api4.photos=[p[1][0].copy()]
apply(api4,m,plan(api4,m,'test@example.org'))
assert len(api4.report)==1 and len(api4.photos)==16 and api4.report[0]['statut']=='Terminé'
print('PASS: contrôle sans écriture ; import 48 objets JPEG, aucun PDF source ; réimport idempotent ; mauvaise référence refusée ; doublon refusé ; reprise après interruption.')
