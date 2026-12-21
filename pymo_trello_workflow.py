"""Demandes Trello PYMO. Réconciliation des colonnes depuis Trello et ESI.
Pas de création physique de réception/sortie, pas de modification des stocks.
"""
import base64, hashlib, hmac, json, os, re, time
from datetime import datetime, timezone, timedelta
from urllib.parse import quote, urlsplit, urlencode
from urllib.request import Request
from urllib.error import HTTPError, URLError
from trello_pymo import (ReadOnlyTrello, TrelloError, API, MAX_BODY, ACTIVE, EXCLUDED,
                         valid_id, safe_board_id, normalized, brief, project_card, rows)

TABLE='esi_pymo_trello_demands'
HOOK_TABLE='esi_pymo_trello_webhooks'
KINDS=('À qualifier','Manutention','Inventaire','Constat','Réception','Enlèvement','Emballage','Déballage','Colisage','Réétiquetage','Autre')
TRANSITIONS={'a_faire':'en_cours','en_cours':'termine'}
STATUS_LABEL={'a_faire':'À faire','en_cours':'En cours','termine':'Terminé'}
NEXT_LIST={'en_cours':'manutentions en cours','termine':'manutentions terminees'}
COLUMN_KEYS={'manutentions a faire':'a_faire','manutentions en cours':'en_cours',
    'manutentions terminees':'termine','etiquettes a changer':'etiquettes',
    'depart enlevement client fournisseur dhl':'depart','avis d arrivee':'arrivee'}
PAGE_SIZE=100
CARD_FIELDS='id,name,desc,idBoard,idList,closed,shortLink,labels,due,badges,pos,dateLastActivity'

def column_key(name):
    return COLUMN_KEYS.get(normalized(str(name or '').replace('’', "'")))

def column_status(key):
    return key if key in ('en_cours','termine') else 'a_faire'

def reconcile_record(card,col,bid,key):
    item=record(card,col,bid,key)
    column=column_key(col.get('name'))
    if not item or not column:return None
    activity=safe_due(card.get('dateLastActivity'))
    if not activity:raise TrelloError('Date d’activité Trello manquante : lot non importé.')
    pos=card.get('pos')
    if not isinstance(pos,(int,float)) or not __import__('math').isfinite(pos):pos=None
    return dict(item,status=column_status(column),trello_column_key=column,
                trello_activity_at=activity,trello_position=pos)

def reconcile(db,records):
    if records:
        return db('POST','rpc/esi_pymo_trello_reconcile','',{'p_cards':records},timeout=10)
    return 0


def enabled(env=None):
    return str((os.environ if env is None else env).get('TRELLO_ENABLED','false')).strip().lower()=='true'

def write_enabled(env=None):
    env = os.environ if env is None else env
    return enabled(env) and str(env.get("TRELLO_WRITE_ENABLED", "false")).strip().lower() == "true"

def require_write():
    if not write_enabled():
        raise TrelloError("Écriture Trello désactivée. Aucun changement sur le tableau client.")

def callback_url(env=None):
    env=os.environ if env is None else env
    url=str(env.get('TRELLO_WEBHOOK_URL','')).strip()
    u=urlsplit(url)
    if u.scheme!='https' or not u.hostname or u.username or u.password or u.query or u.fragment or u.path!='/agent-pymo/trello/webhook':
        raise TrelloError('TRELLO_WEBHOOK_URL doit être une URL HTTPS exacte vers /agent-pymo/trello/webhook.')
    return url

def verify_hook(body, signature, env=None):
    env=os.environ if env is None else env
    secret=str(env.get('TRELLO_API_SECRET','')).strip()
    if not secret or not isinstance(signature,str) or not re.fullmatch(r'[A-Za-z0-9+/]{27}=',signature):return False
    try: callback=callback_url(env)
    except TrelloError:return False
    value=base64.b64encode(hmac.new(secret.encode(),body+callback.encode(),hashlib.sha1).digest()).decode('ascii')
    return hmac.compare_digest(value,signature)

def board_key():
    value=str(os.environ.get('TRELLO_BOARD_ID','')).strip()
    if not safe_board_id(value):raise TrelloError('Identifiant du tableau PYMO manquant ou invalide.')
    return value

def board_filter():return 'board_key=eq.'+board_key()

def utcnow():return datetime.now(timezone.utc).isoformat()
def safe_due(value):
    if not isinstance(value,str):return None
    try:
        d=datetime.fromisoformat(value.replace('Z','+00:00'))
        return d.isoformat() if d.tzinfo else None
    except (ValueError,OverflowError):return None

def classify(list_name,title,desc):
    n=normalized(str(list_name or '').replace('’', "'"))
    if n=='avis d arrivee':return 'Réception'
    if n=='depart enlevement client fournisseur dhl':return 'Enlèvement'
    if n=='etiquettes a changer':return 'Réétiquetage'
    words=normalized(title+' '+desc).split()
    tags=[]
    for key,label in [('inventaire','Inventaire'),('constat','Constat'),('colisage','Colisage'),('emballage','Emballage'),('deballage','Déballage'),('etiquette','Réétiquetage'),('manutention','Manutention')]:
        if key in words or key+'s' in words:tags.append(label)
    return tags[0] if len(tags)==1 else 'À qualifier'

def record(card,col,board,key):
    if not valid_id(card.get('id')) or card.get('idBoard')!=board or card.get('idList')!=col.get('id') or card.get('closed') is not False:return None
    display=project_card(card)
    title=brief(card.get('name'),240) or '(Sans titre)'
    desc=brief(card.get('desc'),4000)
    labels=display['labels']; labs=set(normalized(x) for x in labels)
    return dict(card_id=card['id'],board_id=board,board_key=key,title=title,description=desc,kind=classify(col['name'],title,desc),source_list=brief(col['name'],160),source_list_id=col['id'],observed_list_id=col['id'],card_url=display['url'],references_detected=display['references'],labels=labels,priority=2 if 'urgent' in labs else 1 if 'important' in labs else 0,due_at=safe_due(card.get('due')),attachment_count=display['attachments'])

class Gateway(ReadOnlyTrello):
    """Écrit uniquement un idList vérifié ou enregistre un webhook explicite."""
    def context(self):
        b=self._get('/boards/'+self.board_id,{'fields':'name,closed,shortLink'})
        if not isinstance(b,dict) or not valid_id(b.get('id')) or b.get('closed') is not False or normalized(b.get('name'))!='pymo' or (self.board_id.lower()!=b['id'].lower() and self.board_id!=b.get('shortLink')):raise TrelloError('Tableau PYMO non confirmé.')
        bid=b['id']; allcols=rows(self._get('/boards/'+bid+'/lists',{'filter':'open','fields':'name,closed,idBoard'}))
        cols=[c for c in allcols if c.get('closed') is False and valid_id(c.get('id')) and c.get('idBoard')==bid]
        return bid,cols
    def _write(self,method,path,params):
        require_write()
        # Path construit exclusivement par move/register. Pas de token dans URL, ni redirection.
        url=API+path+('?' + urlencode(params) if method=='POST' else '')
        req=Request(url,method=method,data=b'' if method=='POST' else json.dumps(params).encode(),headers={'Authorization':self._auth,'Content-Type':'application/json','Accept':'application/json'})
        try:
            with self._opener.open(req,timeout=5) as response:
                data=response.read(MAX_BODY+1)
                if len(data)>MAX_BODY:raise TrelloError('Réponse Trello trop volumineuse.')
                return json.loads(data)
        except HTTPError as exc:
            code=exc.code;exc.close()
            raise TrelloError(f'Trello a refusé la mise à jour (HTTP {code}).') from None
        except (URLError,TimeoutError,OSError,ValueError):raise TrelloError('Mise à jour Trello non confirmée. Réessayez.') from None
    def _write_json(self,method,path,params):
        require_write()
        if method != 'POST' or path != '/cards':
            raise TrelloError('Opération Trello non autorisée.')
        req=Request(API+path,method=method,data=json.dumps(params).encode('utf-8'),headers={'Authorization':self._auth,'Content-Type':'application/json','Accept':'application/json'})
        try:
            with self._opener.open(req,timeout=8) as response:
                data=response.read(MAX_BODY+1)
                if len(data)>MAX_BODY:raise TrelloError('Réponse Trello trop volumineuse.')
                return json.loads(data)
        except (HTTPError,URLError,TimeoutError,OSError,ValueError):
            raise TrelloError('Création Trello non confirmée.') from None
    def upload_client_attachment(self,cid,bid,name,mime,data):
        require_write()
        if not valid_id(cid) or not valid_id(bid) or not re.fullmatch(r'[A-Za-z0-9_.-]{1,160}',name) or mime not in ('application/pdf','image/jpeg','image/png') or not 0<len(data)<=5*1024*1024:
            raise TrelloError('Pièce jointe invalide.')
        current,item=self.read_one(cid,bid)
        if not item:raise TrelloError('Carte PYMO non confirmée pour la pièce jointe.')
        boundary='ESIPYMO'+__import__('uuid').uuid4().hex
        body=(('--'+boundary+'\r\nContent-Disposition: form-data; name="file"; filename="'+name+'"\r\nContent-Type: '+mime+'\r\n\r\n').encode('ascii')+data+
              ('\r\n--'+boundary+'--\r\n').encode('ascii'))
        req=Request(API+'/cards/'+cid+'/attachments',method='POST',data=body,headers={'Authorization':self._auth,'Content-Type':'multipart/form-data; boundary='+boundary,'Accept':'application/json'})
        try:
            with self._opener.open(req,timeout=12) as response:
                raw=response.read(MAX_BODY+1)
                if len(raw)>MAX_BODY:raise TrelloError('Réponse Trello trop volumineuse.')
                result=json.loads(raw)
                if not isinstance(result,dict) or not valid_id(result.get('id')):raise TrelloError('Pièce jointe non confirmée.')
                return result['id']
        except (HTTPError,URLError,TimeoutError,OSError,ValueError):
            raise TrelloError('Pièce jointe Trello non confirmée.') from None
    def read_active(self):
        bid,cols=self.context(); out=[];errors=[];known=set()
        for col in cols:
            name=normalized(col.get('name'))
            if name not in ACTIVE:continue
            if name in known:errors.append('Colonne en double : '+brief(col['name'],120));continue
            known.add(name)
            try:
                cards=rows(self._get('/lists/'+col['id']+'/cards'))
                if len(cards)>200:raise TrelloError('Plus de 200 cartes, import de cette colonne suspendu.')
                for card in cards:
                    item=record(card,col,bid,self.board_id)
                    if item:out.append(item)
            except TrelloError as e:errors.append(brief(col['name'],100)+' : '+str(e))
        unique={x['card_id']:x for x in out}
        return bid,list(unique.values()),errors
    def read_page(self,before=None):
        # Trello pagination by creation date; reject repeated/non-progressing pages.
        if before is not None and not valid_id(before):raise TrelloError('Curseur Trello invalide.')
        bid,cols=self.context()
        recognized=[c for c in cols if column_key(c.get('name')) is not None]
        keys=[column_key(c['name']) for c in recognized]
        if len(keys)!=6 or len(set(keys))!=6:raise TrelloError('Les six colonnes PYMO doivent être présentes et uniques.')
        by_id={c['id']:c for c in recognized}
        params={'filter':'open','fields':CARD_FIELDS,'limit':str(PAGE_SIZE)}
        if before:params['before']=before
        raw=rows(self._get('/boards/'+bid+'/cards',params))
        if len(raw)>PAGE_SIZE:raise TrelloError('Pagination Trello non confirmée.')
        ids=[c.get('id') for c in raw]
        if any(c.get('idBoard')!=bid or c.get('closed') is not False for c in raw):raise TrelloError('Carte hors tableau ou archivée dans la page : actualisez.')
        if any(not valid_id(cid) for cid in ids) or len(set(ids))!=len(ids):
            raise TrelloError('Page Trello invalide ou dupliquée.')
        if before and any(cid.lower()>=before.lower() for cid in ids):
            raise TrelloError('Le curseur Trello n’avance pas : import suspendu.')
        items=[]
        for card in raw:
            col=by_id.get(card.get('idList'))
            if col:
                item=reconcile_record(card,col,bid,self.board_id)
                if item:items.append(item)
        cursor=min(ids,key=str.lower) if len(ids)==PAGE_SIZE else None
        return bid,items,cursor,len(raw)

    def read_one(self,card_id,model_id):
        if not valid_id(card_id) or not valid_id(model_id):return None,None
        bid,cols=self.context()
        if bid!=model_id:return None,None
        card=self._get('/cards/'+card_id,{'fields':CARD_FIELDS})
        if not isinstance(card,dict) or card.get('id')!=card_id or card.get('idBoard')!=bid:return None,None
        col=next((x for x in cols if x['id']==card.get('idList')),None)
        if not col or card.get('closed') is not False:return card,None
        return card,reconcile_record(card,col,bid,self.board_id) if column_key(col.get('name')) is not None else None
    def move(self,entry):
        require_write()
        bid,cols=self.context();cid=entry['card_id']
        if bid!=entry['board_id'] or not valid_id(cid):raise TrelloError('Demande hors tableau PYMO.')
        key=entry.get('trello_column_key')
        if key in COLUMN_KEYS.values():
            targets=[c for c in cols if column_key(c.get('name'))==key]
        elif entry['status']=='a_faire': targets=[c for c in cols if c['id']==entry['source_list_id'] and normalized(c.get('name')) in ACTIVE]
        else: targets=[c for c in cols if normalized(c.get('name'))==NEXT_LIST.get(entry['status'])]
        if len(targets)!=1:raise TrelloError('Colonne Trello de destination introuvable ou ambiguë.')
        target=targets[0]['id']; actual=self._get('/cards/'+cid,{'fields':'id,idBoard,idList,closed,dateLastActivity,pos'})
        if not isinstance(actual,dict) or actual.get('id')!=cid or actual.get('idBoard')!=bid or actual.get('closed') is not False:raise TrelloError('Carte absente, archivée ou hors tableau. Statut ESI conservé.')
        if actual.get('idList')!=target:
            baseline=entry.get('synced_list_id') or entry.get('source_list_id')
            if key and actual.get('idList')!=baseline:
                raise TrelloError('Carte déplacée dans Trello depuis la dernière synchronisation.')
            result=self._write('PUT','/cards/'+cid,{'idList':target})
            if not isinstance(result,dict) or result.get('id')!=cid or result.get('idList')!=target:raise TrelloError('Déplacement Trello non confirmé.')
            actual=result
        self.last_move_activity=safe_due(actual.get('dateLastActivity'))
        pos=actual.get('pos')
        self.last_move_position=pos if isinstance(pos,(int,float)) and __import__('math').isfinite(pos) else None
        if key and not self.last_move_activity:raise TrelloError('Date de modification Trello non confirmée.')
        return target
    def register(self,bid,url):
        require_write()
        actual,_=self.context()
        if actual!=bid or url!=callback_url():raise TrelloError('Configuration du webhook invalide.')
        value=self._write('POST','/webhooks/',{'idModel':bid,'callbackURL':url,'description':'ESI-TICKETS PYMO'})
        if not isinstance(value,dict) or not valid_id(value.get('id')) or value.get('idModel')!=bid or value.get('callbackURL')!=url:raise TrelloError('Création du webhook non confirmée.')
        return value['id']

def get_entry(db,cid):
    if not valid_id(cid):return None
    found=db('GET',TABLE,'select=*&card_id=eq.'+cid+'&'+board_filter()+'&limit=1',timeout=6) or []
    return found[0] if found else None

def ingest(db,records):
    if records:db('POST','rpc/esi_pymo_trello_intake','',{'p_cards':records},timeout=10)

def patch(db,cid,query,payload):
    return db('PATCH',TABLE,'card_id=eq.'+cid+'&'+board_filter()+'&'+query,payload,prefer='return=representation',timeout=6) or []

def transition(db,cid,expected,revision,agent):
    if expected not in TRANSITIONS:raise TrelloError('Transition non autorisée.')
    row=get_entry(db,cid)
    if not row or row.get('status')!=expected or row.get('revision')!=revision:raise TrelloError('Cette demande a déjà changé. Actualisez la page.')
    if row.get('sync_state')=='sending':raise TrelloError('Synchronisation en cours. Réessayez dans quelques instants.')
    target=TRANSITIONS[expected]
    result=patch(db,cid,f'status=eq.{expected}&revision=eq.{revision}&sync_state=neq.sending',{'status':target,'revision':revision+1,'agent_name':agent[:150],'updated_at':utcnow(),'sync_state':'pending' if write_enabled() else 'none','sync_error':''})
    if not result:raise TrelloError('Cette demande a déjà changé. Actualisez la page.')
    return result[0]

def move_column(db,cid,expected,revision,target,agent):
    require_write()
    if target not in COLUMN_KEYS.values():raise TrelloError('Colonne de destination invalide.')
    row=get_entry(db,cid)
    if not row or row.get('status')!=expected or row.get('revision')!=revision:
        raise TrelloError('Cette demande a déjà changé. Actualisez.')
    current=row.get('trello_column_key')
    if not current:raise TrelloError('Actualisez les demandes Trello avant de changer leur colonne.')
    if current==target:raise TrelloError('La demande est déjà dans cette colonne.')
    if row.get('sync_state') in ('sending','pending','error'):
        raise TrelloError('Synchronisation précédente à résoudre avant un nouveau déplacement.')
    if not valid_id(row.get('synced_list_id')):raise TrelloError('Colonne Trello actuelle non confirmée.')
    result=patch(db,cid,f'status=eq.{expected}&revision=eq.{revision}&sync_state=eq.synced',
        {'status':column_status(target),'trello_column_key':target,'revision':revision+1,
         'agent_name':agent[:150],'updated_at':utcnow(),'sync_state':'pending','sync_error':''})
    if not result:raise TrelloError('Cette demande a déjà changé. Actualisez.')
    return result[0]

def use_trello_status(db,cid,revision):
    # Explicit resolution: re-read actual Trello column; no outgoing change.
    row=get_entry(db,cid)
    if not row or row.get('revision')!=revision or row.get('sync_state') not in ('pending','error'):
        raise TrelloError('Demande modifiée. Actualisez.')
    _,item=Gateway().read_one(cid,row['board_id'])
    if not item:raise TrelloError('Carte non visible dans les six colonnes Trello.')
    stamp=row.get('trello_activity_at')
    guard='trello_activity_at='+('eq.'+quote(stamp,safe='') if stamp else 'is.null')
    changed=patch(db,cid,f'revision=eq.{revision}&sync_state=eq.{row["sync_state"]}&'+guard,
        {'status':item['status'],'trello_column_key':item['trello_column_key'],
         'revision':revision+1,'agent_name':'Trello','updated_at':utcnow(),
         'observed_list_id':item['observed_list_id'],'synced_list_id':item['observed_list_id'],
         'trello_activity_at':item['trello_activity_at'],'trello_position':item['trello_position'],
         'sync_state':'synced','sync_error':''})
    if not changed:raise TrelloError('Demande modifiée. Actualisez.')

def sync_entry(db,cid,gateway_factory=Gateway):
    require_write()
    row=get_entry(db,cid)
    if not row:raise TrelloError('Demande inconnue.')
    state=row.get('sync_state'); revision=row['revision']
    if state=='sending':
        started=safe_due(row.get('sync_started_at'))
        if not started or datetime.fromisoformat(started)>datetime.now(timezone.utc)-timedelta(minutes=2):raise TrelloError('Synchronisation déjà en cours.')
        condition='sync_state=eq.sending&sync_started_at=eq.'+quote(row['sync_started_at'],safe='')
    else:condition='sync_state=eq.'+state
    stamp=utcnow()
    claimed=patch(db,cid,f'revision=eq.{revision}&'+condition,{'sync_state':'sending','sync_started_at':stamp})
    if not claimed:raise TrelloError('Demande modifiée par un autre agent.')
    query=f'revision=eq.{revision}&sync_state=eq.sending&sync_started_at=eq.'+quote(stamp,safe='')
    try:
        gateway=gateway_factory();target=gateway.move(claimed[0])
    except Exception as exc:
        message=str(exc) if isinstance(exc,TrelloError) else 'Trello non confirmé. Réessayer.'
        patch(db,cid,query,{'sync_state':'error','sync_error':message})
        return False
    payload={'sync_state':'synced','synced_list_id':target,'observed_list_id':target,'sync_error':''}
    activity=getattr(gateway,'last_move_activity',None)
    if activity:
        payload['trello_activity_at']=activity
        payload['trello_position']=getattr(gateway,'last_move_position',None)
    result=patch(db,cid,query,payload)
    return bool(result)

def qualified(db,cid,new_kind,revision):
    if new_kind not in KINDS:raise TrelloError('Type de demande invalide.')
    changed=patch(db,cid,'revision=eq.'+str(revision)+'&status=neq.termine&sync_state=neq.sending',{'kind':new_kind,'revision':revision+1,'updated_at':utcnow()})
    if not changed:raise TrelloError('Demande modifiée ou terminée. Actualisez.')

def get_hook(db,bid):
    return (db('GET',HOOK_TABLE,'select=*&board_id=eq.'+bid+'&limit=1',timeout=6) or [None])[0]

def prepare_registration(db):
    """Claim durable; registration itself runs after the browser response.
    Trello's callback HEAD must not wait behind the same single Gunicorn worker.
    """
    require_write()
    if not str(os.environ.get('TRELLO_API_SECRET','')).strip():raise TrelloError('TRELLO_API_SECRET manquant.')
    url=callback_url();bid,_=Gateway().context();old=get_hook(db,bid);stamp=utcnow()
    if old:
        if old.get('callback_url')!=url:raise TrelloError('Un webhook existe avec une autre URL. Contactez l’administrateur.')
        if old.get('registration_state')=='active':return None
        started=safe_due(old.get('registration_started_at'))
        if old.get('registration_state')=='pending' and started and datetime.fromisoformat(started)>datetime.now(timezone.utc)-timedelta(minutes=2):raise TrelloError('Installation déjà en cours. Actualisez dans quelques instants.')
        query='board_id=eq.'+bid+'&registration_state=eq.'+old['registration_state']+'&registration_started_at=eq.'+quote(old['registration_started_at'],safe='')
        claim=db('PATCH',HOOK_TABLE,query,{'registration_state':'pending','registration_started_at':stamp,'registration_error':''},prefer='return=representation',timeout=6) or []
    else:
        claim=db('POST',HOOK_TABLE,'on_conflict=board_id',[{'board_id':bid,'callback_url':url,'registration_started_at':stamp}],prefer='resolution=ignore-duplicates,return=representation',timeout=6) or []
    if not claim:raise TrelloError('Installation déjà en cours. Actualisez.')
    return bid,url,stamp

def perform_registration(db,claim):
    bid,url,stamp=claim
    query='board_id=eq.'+bid+'&registration_state=eq.pending&registration_started_at=eq.'+quote(stamp,safe='')
    try:
        hid=Gateway().register(bid,url)
        db('PATCH',HOOK_TABLE,query,{'webhook_id':hid,'registration_state':'active','registered_at':utcnow(),'registration_error':''},timeout=6)
    except Exception:
        try:db('PATCH',HOOK_TABLE,query,{'registration_state':'error','registration_error':'Installation du webhook non confirmée. Vérifiez URL/API et réessayez.'},timeout=6)
        except Exception:pass

def webhook_event(db,data,gateway_factory=Gateway):
    # Webhook signé : relire l’état courant de la carte, jamais les données fournies seules.
    if not isinstance(data,dict):return
    action=data.get('action') or {}; model=data.get('model') or {}
    if not isinstance(action,dict) or not isinstance(model,dict):return
    if action.get('type') not in ('createCard','copyCard','updateCard','addLabelToCard','removeLabelFromCard','addAttachmentToCard','deleteAttachmentFromCard'):return
    details=action.get('data') or {}; raw=details.get('card') or {} if isinstance(details,dict) else {}
    cid=raw.get('id') if isinstance(raw,dict) else None;bid=model.get('id')
    if not valid_id(cid) or not valid_id(bid):return
    hook=get_hook(db,bid)
    if not hook or hook.get('registration_state')!='active':return
    card,item=gateway_factory().read_one(cid,bid)
    if item:reconcile(db,[item])
    elif card:
        entry=get_entry(db,cid)
        if entry and entry.get('board_id')==bid and valid_id(card.get('idList')):
            patch(db,cid,'board_id=eq.'+bid,{'observed_list_id':card['idList'],'last_seen_at':utcnow()})

