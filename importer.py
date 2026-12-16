"""One-off importer for the historical report of ESI-3503; Python standard library only."""
import argparse, getpass, hashlib, json, os, sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import quote, urlencode, urlsplit
from urllib.request import Request, urlopen
from urllib.error import HTTPError, URLError

ROOT = Path(__file__).resolve().parent
BUCKET = "esi-constats-prive"
TARGET = "ESI-3503"
INVENTORY = "10004735"
CLIENT = "PYMO"

class ApiError(Exception):
    def __init__(self,status,body):
        self.status=status
        self.body=body
        super().__init__(f"API HTTP {status}: {body[:300]}")
class API:
    def __init__(self,url,key):
        u=urlsplit(url)
        if u.scheme!='https' or not u.hostname or not u.hostname.endswith('.supabase.co') or u.username or u.password or u.path not in ('','/') or u.query or u.fragment or u.port:
            raise ValueError("URL Supabase de projet HTTPS attendue (https://xxx.supabase.co).")
        self.base=url.rstrip('/')
        self.key=key
    def req(self,method,path,data=None,mime=None,prefer=None):
        headers={'Authorization':'Bearer '+self.key,'apikey':self.key}
        if mime: headers['Content-Type']=mime
        if prefer: headers['Prefer']=prefer
        if path.startswith('/storage/v1/object/') and method=='POST': headers['x-upsert']='false'
        try:
            with urlopen(Request(self.base+path,data=data,headers=headers,method=method),timeout=120) as r:
                return r.read()
        except HTTPError as e:
            msg=e.read().decode('utf-8','replace')
            raise ApiError(e.code,msg.replace(self.key,'[masqué]')) from None
        except URLError:
            raise RuntimeError("Connexion Supabase impossible. Aucune nouvelle tentative automatique.") from None
    def db(self,method,table,filters=None,payload=None):
        path='/rest/v1/'+table
        if filters: path+='?'+urlencode(filters)
        data=None if payload is None else json.dumps(payload,ensure_ascii=False).encode()
        raw=self.req(method,path,data,'application/json','return=representation' if method!='GET' else None)
        return json.loads(raw) if raw else []
    def check_bucket(self):
        r=json.loads(self.req('GET','/storage/v1/bucket/'+quote(BUCKET,safe='')))
        if r.get('public') is not False:
            raise RuntimeError("Le stockage privé attendu n’a pas été confirmé.")
    def upload(self,path,raw,mime):
        p='/storage/v1/object/'+BUCKET+'/'+quote(path,safe='/')
        try: self.req('POST',p,raw,mime)
        except ApiError as e:
            # On ne réécrit jamais un objet existant. Une reprise ne passe
            # que si l'objet téléchargé est octet pour octet identique.
            if e.status not in (400,409): raise
            try: old=self.req('GET',p)
            except ApiError: raise e from None
            if old!=raw: raise RuntimeError("Objet déjà présent avec contenu différent : "+path)
        got=self.req('GET',p)
        if hashlib.sha256(got).digest()!=hashlib.sha256(raw).digest():
            raise RuntimeError("Vérification Storage échouée : "+path)

def sha(b): return hashlib.sha256(b).hexdigest()
def scalar(x): return str(x or '').strip()
def norm(x): return ' '.join(scalar(x).casefold().split())
def exact_paths(obj,needle,path='raw_json'):
    if isinstance(obj,dict):
        return [v for k,val in obj.items() for v in exact_paths(val,needle,path+'.'+str(k))]
    if isinstance(obj,list):
        return [] # Ne pas utiliser les références d'autres objets d'une liste.
    return [path] if scalar(obj)==needle else []
def file_bytes(relative):
    p=(ROOT/relative).resolve()
    if not p.is_relative_to(ROOT): raise ValueError("Chemin invalide")
    return p.read_bytes()
def load_manifest():
    m=json.loads((ROOT/'manifest.json').read_text(encoding='utf-8'))
    if m['source']['numero_inventaire']!=INVENTORY or m['report_candidate']['client']!=CLIENT or m['matching']['confirmed_target_esi']!=TARGET:
        raise ValueError("Ce paquet est exclusivement réservé au pilote ESI-3503.")
    if sha(file_bytes(m['source']['path']))!=m['source']['sha256']: raise ValueError("PDF source altéré.")
    if len(m['photos'])!=16 or [p['source_page'] for p in m['photos']]!=list(range(2,18)):
        raise ValueError("Le lot ne contient pas les 16 pages attendues.")
    for p in m['photos']:
        if sha(file_bytes(p['files']['original']))!=p['photo_candidate']['sha256']: raise ValueError("Photo altérée.")
        for k in ('thumb','pdf'): file_bytes(p['files'][k])
    return m

def plan(api,m,owner_email):
    a=api.db('GET','articles',{'esi_id':'eq.'+TARGET,'select':'esi_id,reference,description,dossier,client,type_objet,raw_json,source_module','limit':'2'})
    if len(a)!=1: raise RuntimeError("ESI-3503 introuvable ou non unique.")
    a=a[0]
    if norm(a.get('client'))!=norm(CLIENT) or not scalar(a.get('dossier')): raise RuntimeError("Client ou dossier incompatible.")
    raw=a.get('raw_json') or {}
    extra=raw.get('article_fields') or {}
    cat=scalar(extra.get('categorie_metier') or raw.get('categorie_metier')).upper()
    if not cat: cat='PRE-PACKING' if scalar(a.get('type_objet')).upper()=='CONTENANT' else 'ARTICLE'
    if cat!='ARTICLE' or scalar(a.get('type_objet')).upper()=='CONTENANT': raise RuntimeError("ESI-3503 n’est pas un article direct ; arrêt.")
    paths=exact_paths(raw,INVENTORY)
    if scalar(a.get('reference'))==INVENTORY: paths.insert(0,'reference')
    if not paths: raise RuntimeError("L’inventaire 10004735 n’a pas été retrouvé exactement sur ESI-3503. Vérifier la fiche avant import.")
    owners=api.db('GET','utilisateurs_esi',{'email':'eq.'+owner_email,'select':'id,email,nom,prenom,profil','limit':'2'})
    if len(owners)!=1 or owners[0].get('profil') not in ('ADMIN','GESTIONNAIRE'): raise RuntimeError("Propriétaire gestionnaire/admin non trouvé.")
    api.check_bucket()
    owner=owners[0]
    c=m['report_candidate']
    # Le document indique le jour seulement ; midi local est une convention de stockage.
    at=datetime.fromisoformat(m['source']['date_constat']+'T12:00:00+01:00')
    r={k:c[k] for k in ('id','titre','client','lieu','operateur')}
    r.update(dossier=scalar(a['dossier']),owner_id=str(owner['id']),target_esi=TARGET,target_kind='ARTICLE',target_label=' · '.join(v for v in (TARGET,scalar(a.get('reference')),scalar(a.get('description'))) if v),member_esi_ids=[],statut='En cours',observations='',created_at=at.isoformat())
    existing=api.db('GET','esi_constats',{'id':'eq.'+r['id'],'select':'*'})
    if len(existing)>1: raise RuntimeError("Identifiant constat non unique.")
    old=existing[0] if existing else None
    if old:
        fixed=('id','titre','client','lieu','operateur','dossier','owner_id','target_esi','target_kind')
        if any(scalar(old.get(k))!=scalar(r.get(k)) for k in fixed) or old.get('statut') not in ('En cours','Terminé'):
            raise RuntimeError("Conflit avec un constat existant : aucune modification.")
    # Interdire un autre constat du même jour pour cette désignation.
    hist=api.db('GET','esi_constats',{'target_esi':'eq.'+TARGET,'select':'id,titre,created_at,finished_at','limit':'1000'})
    if len(hist)==1000: raise RuntimeError("Historique trop long : contrôle manuel nécessaire.")
    for h in hist:
        if h['id']!=r['id'] and norm(h.get('titre'))==norm(r['titre']) and scalar(h.get('finished_at') or h.get('created_at'))[:10]==m['source']['date_constat']:
            raise RuntimeError("Un constat de même titre et date existe déjà. Aucun doublon ne sera créé.")
    ps=[]
    for i,p in enumerate(m['photos']):
        item=dict(p['photo_candidate'])
        item['created_at']=(at+timedelta(seconds=i)).isoformat()
        ps.append(item)
    prior=api.db('GET','esi_constat_photos',{'constat_id':'eq.'+r['id'],'select':'*','limit':'1000'})
    verify_existing(prior,ps)
    if old and old['statut']=='Terminé' and len(prior)!=len(ps): raise RuntimeError("Historique déjà terminé mais incomplet : contrôle manuel nécessaire.")
    print("Article vérifié :",TARGET,"|",a.get('reference'),"|",a.get('description'),"| dossier",a['dossier'])
    print("Inventaire confirmé :",INVENTORY,"dans",', '.join(paths))
    print("Propriétaire applicatif :",owner.get('prenom'),owner.get('nom'),"| opérateur historique :",r['operateur'])
    print("Constat :",r['titre'],"|",m['source']['date_constat'],"| 16 photos")
    print("État :",old['statut'] if old else 'non importé', f"({len(prior)}/16 photos en base)")
    return r,ps,old,prior,at

def verify_existing(existing,expected):
    by_id={x['id']:x for x in expected}
    for x in existing:
        ref=by_id.get(x['id'])
        if not ref or any(scalar(ref.get(k))!=scalar(x.get(k)) for k in ('id','constat_id','categorie','original_path','mime','octets','sha256')):
            raise RuntimeError("Conflit dans les photos existantes : aucune modification.")

def apply(api,m,p):
    r,ps,old,prior,at=p
    rid=r['id']
    # Toute donnée binaire est envoyée et relue AVANT de créer une ligne visible.
    api.upload(rid+'/source.pdf',file_bytes(m['source']['path']),'application/pdf')
    for photo in m['photos']:
        for k in ('original','thumb','pdf'):
            local=photo['files'][k]
            api.upload(local.removeprefix('storage/'),file_bytes(local),'image/jpeg')
        print('Storage vérifié, page',photo['source_page'])
    if old and old['statut']=='Terminé':
        print("Déjà importé et médias vérifiés : aucun doublon créé.");return
    if not old: api.db('POST','esi_constats',payload=[r])
    seen={x['id'] for x in prior}
    missing=[x for x in ps if x['id'] not in seen]
    if missing: api.db('POST','esi_constat_photos',payload=missing)
    actual=api.db('GET','esi_constat_photos',{'constat_id':'eq.'+rid,'select':'*','limit':'1000'})
    verify_existing(actual,ps)
    if len(actual)!=16: raise RuntimeError("Les 16 photos ne sont pas présentes. Le constat n’est pas finalisé.")
    api.db('PATCH','esi_constats',{'id':'eq.'+rid,'statut':'eq.En cours'},{'statut':'Terminé','finished_at':at.isoformat()})
    final=api.db('GET','esi_constats',{'id':'eq.'+rid,'select':'id,statut,target_esi,finished_at'})
    if len(final)!=1 or final[0]['statut']!='Terminé' or final[0]['target_esi']!=TARGET:
        raise RuntimeError("Finalisation non confirmée. Relancer en mode contrôle.")
    print("IMPORT VÉRIFIÉ : 1 constat terminé, 16 photos, PDF source privé.")
    print("Le PDF source est archivé dans Storage ; V6.3 ne possède pas encore de bouton pour le consulter directement.")

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--apply',action='store_true',help="Importer après contrôle et confirmation explicite.")
    args=parser.parse_args()
    m=load_manifest()
    print("Mode", "IMPORT AVEC CONFIRMATION" if args.apply else "CONTRÔLE SEULEMENT — aucune écriture")
    url=os.getenv('SUPABASE_URL') or input("URL du projet ESI-TICKETS : ").strip()
    key=os.getenv('SUPABASE_SERVICE_KEY') or getpass.getpass("Clé serveur (saisie masquée, jamais envoyée dans le chat) : ").strip()
    if not key: raise ValueError("Clé serveur manquante.")
    email=os.getenv('ESI_IMPORT_OWNER_EMAIL') or input("E-mail du compte ESI-TICKETS administrateur/gestionnaire propriétaire : ").strip()
    api=API(url,key)
    p=plan(api,m,email)
    if not args.apply:
        print("Contrôle terminé. Rien n’a été écrit. Relancer avec --apply pour importer.");return
    if input("Taper exactement IMPORT ESI-3503 pour confirmer : ")!='IMPORT ESI-3503':
        print("Annulé. Aucune écriture.");return
    apply(api,m,p)
if __name__=='__main__':
    try: main()
    except Exception as exc:
        print("ARRÊT :",exc,file=sys.stderr)
        print("En cas d’erreur après confirmation, le script conserve les données déjà créées et peut être relancé en contrôle. Ne pas supprimer à la main.",file=sys.stderr)
        sys.exit(1)
