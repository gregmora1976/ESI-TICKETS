import unittest
from article_duplicate_detection import ArticleIndex, require_review, normal

def article(esi='ESI-1', **kwargs):
    return dict(dict(esi_id=esi, client='PYMO', dossier='100530',
                     categorie_metier='ARTICLE', reference='REF-01',
                     statut_logistique='Sorti'), **kwargs)

class DuplicateTest(unittest.TestCase):
    def test_reference_case_space(self):
        index=ArticleIndex([article()], 'pymo')
        self.assertEqual(index.find(dict(reference=' ref-01 '))[0]['esi_id'],'ESI-1')
    def test_ignore_placeholders(self):
        for placeholder in ('', None, '/', '-', '—','N/A','0','non renseigné'):
            self.assertEqual(normal(placeholder),'')
            self.assertFalse(ArticleIndex([article(reference=placeholder)],'PYMO').find(dict(reference=placeholder)))
    def test_reference_matches_inventory_and_esi(self):
        idx=ArticleIndex([article(oeuvre_inventaire='INV 123')],'PYMO')
        self.assertTrue(idx.find(dict(reference='inv 123')))
        self.assertTrue(idx.find(dict(reference='esi-1')))
    def test_client_category_cancel_scope(self):
        idx=ArticleIndex([article(),article('ESI-2',client='Autre'),
            article('ESI-3',categorie_metier='PACKING'),article('ESI-4',statut_logistique='Réception annulée'),
            article('ESI-5',dossier='100531')],'PYMO')
        self.assertEqual([a['esi_id'] for a in idx.find(dict(reference='REF-01'))],['ESI-1','ESI-5'])
    def test_artist_title_and_dimensions(self):
        idx=ArticleIndex([article(artiste='Éric Test',oeuvre_titre='Test',oeuvre_longueur_cm='10.00',
                                 oeuvre_largeur_cm='20',oeuvre_hauteur_cm='30')],'PYMO')
        self.assertEqual(idx.find(dict(artiste='eric test',oeuvre_titre='test'))[0]['score'],60)
        self.assertEqual(idx.find(dict(artiste='eric test',oeuvre_longueur_cm='10,0',
                      oeuvre_largeur_cm='20.0',oeuvre_hauteur_cm='30'))[0]['score'],40)
        self.assertFalse(idx.find(dict(oeuvre_longueur_cm='10',oeuvre_largeur_cm='20',oeuvre_hauteur_cm='30')))
    def test_existing_linked_status(self):
        idx=ArticleIndex([article(statut_logistique='Réceptionné')],'PYMO')
        row=dict(esi_id='ESI-1',reference='REF-01')
        self.assertFalse(idx.find(row))
        self.assertEqual(idx.find(row,check_linked=True)[0]['kind'],'statut')
        for status in ('Sorti','Créé'):
            self.assertFalse(ArticleIndex([article(statut_logistique=status)],'PYMO').find(row,check_linked=True))
    def test_exclude_ticket_units_and_children(self):
        idx=ArticleIndex([article(),article('ESI-2',parent_esi='ESI-1'),article('ESI-3')],'PYMO')
        self.assertEqual([a['esi_id'] for a in idx.find(dict(reference='REF-01'),exclude=['ESI-1'])],['ESI-3'])
    def test_acknowledgement_is_required_and_fresh(self):
        rows={'0':dict(reference='REF-01')}
        review=ArticleIndex([article()],'PYMO').review(rows)
        with self.assertRaises(ValueError):require_review(review,None)
        require_review(review,review['token'])
        changed=ArticleIndex([article(statut_logistique='Réceptionné')],'PYMO').review(rows)
        with self.assertRaises(ValueError):require_review(changed,review['token'])
        require_review(ArticleIndex([],'PYMO').review(rows),None)


# Tests HTTP sur base simulée, aucune connexion Supabase ni écriture réelle.
class DuplicateRouteTest(unittest.TestCase):
    def setUp(self):
        from flask import Flask, g, jsonify
        from unittest.mock import patch
        import agent_pymo
        from reception_article_details import initial_fields
        self.app=Flask(__name__)
        self.app.secret_key='test-only'
        self.role='ADMIN'
        self.articles=[article(),article('ESI-2',client='Autre'),article('ESI-3',dossier='100531')]
        self.writes=[]
        @self.app.before_request
        def login():
            g.esi_user=dict(profil=self.role,prenom='Test',nom='Agent')
        def create(form_override):
            self.writes.append(form_override)
            return jsonify(ok=True,id='ARR-TEST')
        def native(*args,**kwargs):
            self.writes.append(kwargs)
            return jsonify(ok=False,error='Arrêt intentionnel du moteur simulé'),409
        def pages(table,query):
            if table!='articles':return []
            if 'esi_id=eq.' in query:return [a for a in self.articles if 'esi_id=eq.'+a['esi_id'] in query]
            if 'dossier=eq.' in query:return [a for a in self.articles if 'dossier=eq.'+a['dossier'] in query and a['client']=='PYMO']
            return self.articles
        agent_pymo.register_agent_pymo(self.app,dict(_reporting_paginated_rows=pages,_article_row_to_public=lambda a:a,
             _article_dossier_identity=lambda d:dict(client='PYMO'),api_create_ticket=create,api_reception_avis_arrivee=native))
        self.client=self.app.test_client()
        with self.client.session_transaction() as session: session['esi_csrf']='csrf-test'
        self.headers={'X-ESI-CSRF':'csrf-test'}
        self.avis=dict(client='PYMO',dossier_ref='100530',projet='Expo',coordinateur='Test',
                       date_reception_prevue='2026-12-22',items=[dict(reference='REF-01',description='Table',quantite='1',dossier='100530')])
        self.info=dict(client='PYMO',dossier='100530',rows=[dict(ids=['ESI-9'])])
        self.units=[dict(key='0:0:0',esi_id='ESI-9',dossier='100530',index=0,unit_offset=0,part_index=0,
                         fields=initial_fields(dict(reference='REF-01')))]
        self.payload=dict(plan='plan-test',article_details={},lieu_stockage='Louvres',
                          groups=['Carton'],assignments=[dict(key='0:0:0',group=0)],items=[])
        self.patches=[patch('agent_pymo.scoped_arrival',return_value=({},self.info)),
                      patch('agent_pymo.prepare_arrival',return_value=([],self.units,[],'plan-test'))]
        for p in self.patches:p.start();self.addCleanup(p.stop)

    def test_creation_requires_confirmation_and_filters_client(self):
        import json
        u='/agent-pymo/api/nouvel-avis'
        review=self.client.post(u+'/correspondances?espace=esi',json=self.avis,headers=self.headers).get_json()
        self.assertEqual([a['esi_id'] for a in review['matches']['0']],['ESI-1','ESI-3'])
        r=self.client.post(u+'?espace=esi',data={'avis':json.dumps(self.avis)},headers=self.headers)
        self.assertEqual(r.status_code,400);self.assertFalse(self.writes)
        self.avis['duplicate_confirmation']=review['token']
        self.assertEqual(self.client.post(u+'?espace=esi',data={'avis':json.dumps(self.avis)},headers=self.headers).status_code,200)
        self.assertEqual(len(self.writes),1)

    def test_linked_creation_preserves_esi(self):
        import json
        self.avis['items'][0]['esi_id']='ESI-1'
        r=self.client.post('/agent-pymo/api/nouvel-avis?espace=esi',data={'avis':json.dumps(self.avis)},headers=self.headers)
        self.assertEqual(r.status_code,200)
        self.assertEqual(json.loads(self.writes[0]['avisArrivee'])['items'][0]['esi_ids'],['ESI-1'])

    def test_physical_requires_confirmation(self):
        u='/agent-pymo/api/receptions/ARR-TEST'
        r=self.client.post(u+'/correspondances?espace=esi',json=self.payload,headers=self.headers)
        self.assertEqual(r.status_code,200)
        self.assertTrue(r.get_json()['matches']['0:0:0'])
        self.assertEqual(self.client.post(u+'/valider?espace=esi',json=self.payload,headers=self.headers).status_code,400)
        self.assertFalse(self.writes)
        self.payload['duplicate_confirmation']=r.get_json()['token']
        r=self.client.post(u+'/valider?espace=esi',json=self.payload,headers=self.headers)
        self.assertEqual(r.status_code,409)
        self.assertEqual(len(self.writes),1) # moteur natif atteint seulement après contrôle

    def test_csrf_and_role(self):
        u='/agent-pymo/api/nouvel-avis/correspondances'
        self.assertEqual(self.client.post(u+'?espace=esi',json=self.avis).status_code,403)
        self.role='AGENT_PYMO'
        self.assertEqual(self.client.post(u+'?espace=esi',json=self.avis,headers=self.headers).status_code,403)
        self.avis['client']='Autre'
        self.assertEqual(self.client.post(u+'?espace=pymo',json=self.avis,headers=self.headers).status_code,403)

if __name__=='__main__':unittest.main()
