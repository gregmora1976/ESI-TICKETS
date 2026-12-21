"""Client PYMO: validated, durable, at-most-once creation of Trello requests."""
import re, base64, unicodedata
from datetime import datetime
from zoneinfo import ZoneInfo
from uuid import UUID
from urllib.parse import urlencode
from pymo_trello_workflow import (Gateway, TrelloError, board_key, require_write,
    column_key, valid_id, reconcile, rows, normalized, TABLE)

OUTBOX = 'esi_pymo_client_requests'
INCOMING = {'a_faire':'Manutentions · À faire','etiquettes':'Étiquettes à changer',
            'depart':'Départs / Enlèvements','arrivee':'Avis d’arrivée'}
PRIORITIES = {'normal':'','important':'Important','urgent':'Urgent'}
MAX_ATTACHMENT=5*1024*1024

def can_create(user):
    return bool(user and user.get('id') and user.get('profil') in ('ADMIN','CLIENT_PYMO'))

def validate(form):
    def field(name, maximum):
        v = (form.get(name) or '').strip()
        if len(v)>maximum: raise ValueError('Un champ dépasse la longueur autorisée.')
        return v
    token=field('request_id',36)
    try: token=str(UUID(token))
    except ValueError: raise ValueError('Formulaire expiré. Ouvrez une nouvelle demande.') from None
    title=field('title',240); desc=field('description',3000)
    refs=field('references',300); destination=field('column',20)
    priority=field('priority',20); due=field('due',16)
    if not title or destination not in INCOMING or priority not in PRIORITIES:
        raise ValueError('Titre, colonne et priorité requis.')
    if due:
        try: due=datetime.strptime(due,'%Y-%m-%dT%H:%M').replace(tzinfo=ZoneInfo('Europe/Paris')).isoformat()
        except ValueError: raise ValueError('Échéance invalide.') from None
    return token, {'title':title,'description':desc,'references':refs,'column':destination,'priority':priority,'due':due}

def validate_attachment(file):
    if file is None or not file.filename:return None
    raw=file.filename.replace('\\','/').rsplit('/',1)[-1]
    name=unicodedata.normalize('NFKD',raw).encode('ascii','ignore').decode()
    name=re.sub(r'[^A-Za-z0-9._-]+','_',name).strip('._')
    if len(name)>160:raise ValueError('Nom de document trop long.')
    data=file.stream.read(MAX_ATTACHMENT+1)
    if not data or len(data)>MAX_ATTACHMENT:raise ValueError('Document vide ou supérieur à 5 Mo.')
    ext=name.rsplit('.',1)[-1].lower()
    types={'pdf':('application/pdf',data.startswith(b'%PDF-')),
           'png':('image/png',data.startswith(b'\x89PNG\r\n\x1a\n')),
           'jpg':('image/jpeg',data.startswith(b'\xff\xd8\xff')),
           'jpeg':('image/jpeg',data.startswith(b'\xff\xd8\xff'))}
    mime,valid=types.get(ext,('',False))
    if not valid:raise ValueError('Document non reconnu : PDF, JPG ou PNG uniquement.')
    return {'name':name,'mime':mime,'data':base64.b64encode(data).decode('ascii')}

def _query(token, owner, key):
    return urlencode({'id':'eq.'+token,'owner_id':'eq.'+str(owner),'board_key':'eq.'+key})

def _marker(token):
    return '[ESI-PYMO:'+token+']'

def prepare_card(gateway,payload,token):
    bid,cols=gateway.context()
    targets=[c for c in cols if column_key(c.get('name'))==payload['column']]
    if len(targets)!=1: raise TrelloError('Colonne de destination introuvable.')
    col=targets[0]
    desc=payload['description']
    if payload['references']:desc='Références : '+payload['references']+'\n\n'+desc
    desc+='\n\n'+_marker(token)
    params={'name':payload['title'],'desc':desc,'idList':col['id'],'pos':'bottom'}
    if payload['due']: params['due']=payload['due']
    if payload['priority']!='normal':
        labels=rows(gateway._get('/boards/'+bid+'/labels',{'fields':'name,idBoard','limit':'1000'}))
        matches=[l['id'] for l in labels if valid_id(l.get('id')) and l.get('idBoard')==bid and normalized(l.get('name'))==payload['priority']]
        if len(matches)!=1: raise TrelloError('Étiquette de priorité Trello absente ou ambiguë. Contactez ESI.')
        params['idLabels']=matches
    return bid,col,params

def create_request(db,user,token,payload,gateway_factory=Gateway,attachment=None):
    """Claim by unique row before any write to Trello. Never resend an ambiguous POST."""
    require_write()
    if not can_create(user): raise PermissionError()
    owner=str(user['id']); key=board_key(); query=_query(token,owner,key)
    claim=db('POST',OUTBOX,'on_conflict=id',[{'id':token,'owner_id':owner,'board_key':key,
            'payload':payload,'state':'sending','attachment':attachment}],prefer='resolution=ignore-duplicates,return=representation',timeout=6) or []
    if not claim:
        prior=db('GET',OUTBOX,query+'&select=state,card_id&limit=1',timeout=6) or []
        if not prior:raise ValueError('Formulaire invalide.')
        return prior[0]['state']
    try:
        g=gateway_factory()
        bid,col,params=prepare_card(g,payload,token)
    except Exception:
        db('PATCH',OUTBOX,query,{'state':'refused','attachment':None},timeout=6)
        return 'refused'
    try:
        # Official Trello create-card API, JSON body. Existing Gateway retains
        # token exclusively on the server and rejects redirects.
        created=g._write_json('POST','/cards',params)
        cid=created.get('id') if isinstance(created,dict) else None
        if not valid_id(cid) or created.get('idBoard')!=bid or created.get('idList')!=col['id']:
            raise TrelloError('Création non confirmée.')
        db('PATCH',OUTBOX,query,{'card_id':cid,'state':'attachment_pending' if attachment else 'created'},timeout=6)
        card,item=g.read_one(cid,bid)
        if not item:raise TrelloError('Carte créée, rapprochement à vérifier.')
        reconcile(db,[item])
        confirmed=db('GET',TABLE,urlencode({'board_key':'eq.'+key,'card_id':'eq.'+cid,'select':'card_id','limit':1}),timeout=6) or []
        if not confirmed or confirmed[0].get('card_id')!=cid:raise TrelloError('Rapprochement ESI non confirmé.')
        if attachment:
            g.upload_client_attachment(cid,bid,attachment['name'],attachment['mime'],base64.b64decode(attachment['data'],validate=True))
            _,item=g.read_one(cid,bid)
            if not item:raise TrelloError('Pièce jointe envoyée, rapprochement à vérifier.')
            reconcile(db,[item])
        db('PATCH',OUTBOX,query,{'state':'synced','attachment':None},timeout=6)
        return 'synced'
    except Exception:
        # In particular after an HTTP timeout no repeat POST is safe.
        return 'uncertain'

def pending_requests(db, user):
    if not can_create(user): return []
    key=board_key()
    result=db('GET',OUTBOX,urlencode({**({} if user['profil']=='ADMIN' else {'owner_id':'eq.'+str(user['id'])}),'board_key':'eq.'+key,
        'state':'in.(sending,created,attachment_pending)','select':'id,payload,state,created_at,card_id','order':'created_at.desc','limit':20}),timeout=6) or []
    pending=[]
    for r in result:
        cid=r.get('card_id')
        if valid_id(cid) and r['state']=='created':
            linked=db('GET',TABLE,urlencode({'board_key':'eq.'+key,'card_id':'eq.'+cid,'select':'card_id','limit':1}),timeout=6) or []
            if linked and linked[0].get('card_id')==cid:continue
        pending.append({'id':r['id'],'title':r.get('payload',{}).get('title','Demande'),'state':r['state']})
    return pending
