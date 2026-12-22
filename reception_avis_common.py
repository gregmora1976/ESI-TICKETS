"""Création commune d'avis d'arrivée ESI. Le profil terrain reste limité à PYMO."""
import json,re
from decimal import Decimal, InvalidOperation
from flask import abort, request, jsonify, render_template, current_app, url_for
from pymo_scope import clean, is_pymo, valid_date

GENERAL_ROLES=('ADMIN','GESTIONNAIRE','DEMANDEUR')
NUMBERS=('longueur_cm','largeur_cm','hauteur_cm','poids_kg')

def scope_for(role, requested):
    if requested not in ('','pymo','esi'): raise ValueError('Espace invalide.')
    if requested=='esi':
        if role not in GENERAL_ROLES: raise PermissionError()
        return 'esi'
    if role not in (*GENERAL_ROLES,'AGENT_PYMO'): raise PermissionError()
    return 'pymo'

def text_field(value,maximum=250):
    if value is not None and not isinstance(value,(str,int,float)): raise ValueError('Champ texte invalide.')
    value=clean(value)
    if len(value)>maximum: raise ValueError('Un champ dépasse la longueur autorisée.')
    return value

def numeric(value):
    value=text_field(value,40).replace(',','.')
    if not value: return ''
    try: number=Decimal(value)
    except InvalidOperation: raise ValueError('Dimensions ou poids invalides.')
    if not number.is_finite() or number<0 or number>1000000 or number.adjusted()<-9:
        raise ValueError('Dimensions ou poids hors limites.')
    return format(number.normalize(),'f')

def measurements(item):
    result={k:numeric(item.get(k)) for k in NUMBERS}
    l,w,h=(Decimal(result[k]) if result[k] else None for k in NUMBERS[:3])
    result['volume_m3']=format(l*w*h/Decimal(1000000),'.6f') if None not in (l,w,h) else ''
    result['surface_m2']=format(l*w/Decimal(10000),'.6f') if None not in (l,w) else ''
    return result

def clean_avis(raw,scope,check_dossier,lookup_article):
    if not isinstance(raw,dict): raise ValueError('Données invalides.')
    dossier=text_field(raw.get('dossier_ref'),60)
    client='PYMO' if scope=='pymo' else text_field(raw.get('client'),250)
    if scope=='pymo' and raw.get('client') and not is_pymo(raw['client']): raise PermissionError()
    project=text_field(raw.get('projet'))
    coordinateur=text_field(raw.get('coordinateur'),150)
    date=valid_date(raw.get('date_reception_prevue'))
    heure=text_field(raw.get('heure_reception_prevue'),5)
    if heure and not re.fullmatch(r'(?:[01]\d|2[0-3]):[0-5]\d',heure): raise ValueError('Heure prévue invalide.')
    if not dossier or not client or not coordinateur or not date: raise ValueError('Dossier, client, date et coordinateur obligatoires.')
    checked=set()
    def check(d):
        if d not in checked: check_dossier(d,client);checked.add(d)
    check(dossier)
    rows=raw.get('items')
    if not isinstance(rows,list) or not 1<=len(rows)<=100: raise ValueError('Ajoutez 1 à 100 lignes.')
    seen=set();items=[];total=0
    for row in rows:
        if not isinstance(row,dict): raise ValueError('Ligne invalide.')
        d=text_field(row.get('dossier'),60) or dossier
        p=text_field(row.get('projet')) or project
        esi=text_field(row.get('esi_id'),80)
        q=str(row.get('quantite','1'))
        if not re.fullmatch(r'[1-9]\d{0,2}',q) or int(q)>500: raise ValueError('Quantité comprise entre 1 et 500.')
        qty=int(q)
        if esi:
            if qty!=1 or esi in seen: raise ValueError('Un N° ESI unique correspond à un article.')
            check(d)
            article=lookup_article(d,client,esi)
            if not article: raise ValueError('Article indisponible dans ce dossier et pour ce client.')
            seen.add(esi)
            p=clean(article.get('projet')) or p
            item={k:clean(article.get(k)) for k in ('reference','description',*NUMBERS,'volume_m3','surface_m2')}
            item.update(esi_id=esi,esi_ids=[esi])
        else:
            item=dict(reference=text_field(row.get('reference'),150),description=text_field(row.get('description'),500),**measurements(row))
        check(d)
        if not p: raise ValueError('Projet obligatoire pour chaque ligne.')
        if not item.get('reference') and not item.get('description'): raise ValueError('Référence ou désignation obligatoire.')
        item.update(dossier=d,projet=p,quantite=qty)
        total+=qty
        if total>500: raise ValueError('500 unités maximum par avis.')
        items.append(item)
    def contact(key,fields):
        value=raw.get(key,{})
        if not isinstance(value,dict): raise ValueError('Coordonnées invalides.')
        return {k:text_field(value.get(k),1000 if k=='adresse' else 250) for k in fields}
    def total_field(k):
        sums=Decimal(0)
        for i in items:
            try: value=Decimal(clean(i.get(k)).replace(',','.') or '0')
            except InvalidOperation: continue
            if value.is_finite(): sums+=value*i['quantite']
        return format(sums,'.6f')
    projects=list(dict.fromkeys(i['projet'] for i in items))
    return dict(dossier_ref=dossier,client=client,projet=projects[0] if len(projects)==1 else 'Multiprojets',
                coordinateur=coordinateur,date_reception_prevue=date,heure_reception_prevue=heure,
                expediteur=contact('expediteur',('nom','adresse','contact')),
                transporteur=contact('transporteur',('nom','adresse','contact','reference')),
                commentaire=text_field(raw.get('commentaire'),2500),items=items,
                totaux=dict(volume_m3=total_field('volume_m3'),surface_m2=total_field('surface_m2'),
                            poids_kg=total_field('poids_kg'),quantite=str(total)))

def register_arrival_creation(bp):
    # Import différé : fonctions métier existantes, mêmes contrôles et même moteur d'écriture.
    from agent_pymo import user,csrf,fullname,ns,dossier_format,assert_pymo_dossier,pages,q,error
    def scope():
        try: return scope_for(user()['profil'],request.args.get('espace',''))
        except PermissionError: abort(403)
        except ValueError: abort(400)
    def check_dossier(d,c,s):
        d=dossier_format(d)
        if s=='pymo':
            assert_pymo_dossier(d,allow_new=True)
        else:
            identity=ns()['_article_dossier_identity'](d)
            known=clean(identity.get('client'))
            if known and known.casefold()!=c.casefold(): raise ValueError('Le dossier ne correspond pas au client indiqué.')
    def lookup(d,c,esi):
        rows=pages('articles','select=*&esi_id=eq.'+q(esi)+'&dossier=eq.'+q(d)+'&order=esi_id.asc')
        for raw in rows:
            a=ns()['_article_row_to_public'](raw)
            if clean(a.get('client')).casefold()==c.casefold() and a.get('categorie_metier')=='ARTICLE' and not clean(a.get('statut_logistique')).casefold().startswith('annul'):
                return a
        return None
    def avis_duplicate_review(raw,s):
        from article_duplicate_detection import load_index
        if not isinstance(raw,dict): raise ValueError('Données invalides.')
        c='PYMO' if s=='pymo' else text_field(raw.get('client'),250)
        if s=='pymo' and raw.get('client') and not is_pymo(raw['client']): raise PermissionError()
        if not c: raise ValueError('Renseignez le client.')
        rows=raw.get('items')
        if not isinstance(rows,list) or len(rows)>100: raise ValueError('Lignes invalides.')
        fields={}
        for i,row in enumerate(rows):
            if not isinstance(row,dict): raise ValueError('Ligne invalide.')
            if text_field(row.get('esi_id'),80): continue
            reference=text_field(row.get('reference'),150)
            if reference: fields[str(i)]={'reference':reference,'dossier':text_field(row.get('dossier'),60)}
        if not fields:
            from article_duplicate_detection import snapshot_token
            return dict(matches={},token=snapshot_token({},{}))
        d=text_field(raw.get('dossier_ref'),60)
        if not d: raise ValueError('Renseignez le dossier principal.')
        check_dossier(d,c,s)
        for dossier in {row['dossier'] or d for row in fields.values()}:
            check_dossier(dossier,c,s)
        return load_index(c).review(fields)

    @bp.post('/api/nouvel-avis/correspondances')
    def common_arrival_duplicates():
        s=scope()
        try:
            return jsonify(ok=True,**avis_duplicate_review(request.get_json(silent=True),s))
        except PermissionError: abort(403)
        except ValueError as exc: return error(str(exc))
        except Exception:
            current_app.logger.exception('Contrôle correspondances avis')
            return error('Contrôle des correspondances indisponible.',503)

    @bp.get('/nouvel-avis')
    def common_arrival_new():
        s=scope()
        return render_template('reception_avis_commun.html',scope=s,csrf=csrf(),user_name=fullname(),
                               dossier=clean(request.args.get('dossier'))[:60],
                               retour='/demandeur' if s=='esi' else url_for('agent_pymo.arrival_queue'))
    @bp.get('/api/nouvel-avis/dossier')
    def common_arrival_lookup():
        s=scope()
        try:
            d=dossier_format(request.args.get('dossier'))
            if s=='pymo': assert_pymo_dossier(d,allow_new=True)
            data=ns()['_article_dossier_identity'](d)
            c='PYMO' if s=='pymo' else clean(data.get('client'))
            return jsonify(ok=True,client=c,projet=clean(data.get('projet')),coordinateur=clean(data.get('charge_projet')))
        except ValueError as exc: return error(str(exc))
        except Exception:
            current_app.logger.exception('Identification dossier réception')
            return error('Identification indisponible.',503)
    @bp.get('/api/nouvel-avis/articles')
    def common_arrival_articles():
        s=scope()
        try:
            d=dossier_format(request.args.get('dossier'))
            c='PYMO' if s=='pymo' else clean(request.args.get('client'))
            if not c: raise ValueError('Renseignez le client.')
            check_dossier(d,c,s)
            term=clean(request.args.get('q'))[:150].casefold()
            results=[]
            for raw in pages('articles','select=*&dossier=eq.'+q(d)+'&order=article_no.desc,esi_id.asc'):
                a=ns()['_article_row_to_public'](raw)
                if clean(a.get('client')).casefold()!=c.casefold() or a.get('categorie_metier')!='ARTICLE' or clean(a.get('statut_logistique')).casefold().startswith('annul'): continue
                brief={k:clean(a.get(k)) for k in ('esi_id','dossier','projet','reference','description',*NUMBERS,'volume_m3','surface_m2')}
                if term and term not in ' '.join(brief.values()).casefold(): continue
                results.append(brief)
                if len(results)>100: break
            return jsonify(ok=True,items=results[:100],more=len(results)>100)
        except ValueError as exc: return error(str(exc))
        except Exception:
            current_app.logger.exception('Recherche articles réception')
            return error('Recherche indisponible.',503)
    @bp.post('/api/nouvel-avis')
    def common_arrival_create():
        s=scope()
        try:
            raw=json.loads(request.form.get('avis',''))
            avis=clean_avis(raw,s,lambda d,c:check_dossier(d,c,s),lookup)
            from article_duplicate_detection import require_review
            require_review(avis_duplicate_review(raw,s),raw.get('duplicate_confirmation'))
            if len(request.files.getlist('files'))>20: raise ValueError('20 pièces jointes maximum.')
        except PermissionError: abort(403)
        except (ValueError,TypeError) as exc: return error(str(exc))
        except Exception:
            current_app.logger.exception('Contrôle création avis commun')
            return error('Vérification indisponible.',503)
        try:
            native=dict(module="Avis d'arrivée",dossier=avis['dossier_ref'],preteur=avis['expediteur']['nom'] or '-',
                        ref=avis['transporteur']['reference'] or '-',expo=avis['projet'],objet=avis['projet'],
                        chargeProjet=avis['coordinateur'],dateEmballage=avis['date_reception_prevue'],
                        dateRdv=avis['date_reception_prevue'],commentaire=avis['commentaire'],
                        avisArrivee=json.dumps(avis,ensure_ascii=False))
            response=current_app.make_response(ns()['api_create_ticket'](form_override=native))
            result=response.get_json(silent=True) or {}
            if response.status_code>=400 or not result.get('ok'):
                return error('Création non confirmée. Vérifiez le planning avant de réessayer.',409)
            return jsonify(ok=True,id=result.get('id'))
        except Exception:
            current_app.logger.exception('Création avis commun')
            return error('Création non confirmée. Vérifiez le planning avant de réessayer.',503)
