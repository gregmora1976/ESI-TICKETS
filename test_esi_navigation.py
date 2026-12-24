"""Regression tests for the navigation layer (no Supabase or production data)."""
import unittest
try:
    from flask import Flask, g, session
except ImportError:
    Flask = None

if Flask:
    from esi_navigation import contextual_back, home_for, inject_shell, permitted_page, register_navigation, shell_html
else:
    # Pure checks can also run without Flask in a source-analysis environment.
    # Load only the module's pure functions, without importing the web framework.
    import ast
    from pathlib import Path
    tree = ast.parse(Path(__file__).with_name("esi_navigation.py").read_text())
    tree.body = [node for node in tree.body if not (isinstance(node, ast.ImportFrom) and node.module == "flask")]
    namespace = {}
    exec(compile(tree, "esi_navigation.py", "exec"), namespace)
    contextual_back, home_for, inject_shell, permitted_page, shell_html = (
        namespace[n] for n in ("contextual_back", "home_for", "inject_shell", "permitted_page", "shell_html")
    )


class NavPureTests(unittest.TestCase):
    def test_home(self):
        for role in ("ADMIN", "DEMANDEUR", "GESTIONNAIRE"):
            self.assertEqual(home_for(role), "/demandeur")
        self.assertEqual(home_for("OPERATEUR"), "/operateur/accueil")
        self.assertEqual(home_for("CAISSERIE"), "/caisserie")
        self.assertEqual(home_for("AGENT_PYMO"), "/agent-pymo")

    def test_direct_entry_fallback(self):
        self.assertEqual(contextual_back("/articles", "ADMIN", "", "audit.local"), "/gestion-reception")
        self.assertEqual(contextual_back("/caisserie/planning", "CAISSERIE", None, "audit.local"), "/caisserie")
        self.assertEqual(contextual_back("/agent-pymo/articles", "AGENT_PYMO", "", "audit.local"), "/agent-pymo")

    def test_internal_referrer_queries(self):
        back = contextual_back("/packing/historique", "ADMIN",
                              "https://audit.local/gestion-packing?dossier=TEST&csrf=secret&k=secret",
                              "audit.local")
        self.assertEqual(back, "/gestion-packing?dossier=TEST")

    def test_invalid_referrers(self):
        for referrer in ("https://evil.invalid/articles", "https://audit.local/api/tickets",
                         "https://audit.local//evil.invalid", "https://audit.local/article/ESI-1?k=secret",
                         "https://audit.local/administrateur"):
            self.assertEqual(contextual_back("/reception", "DEMANDEUR", referrer, "audit.local"),
                             "/gestion-reception")
        self.assertEqual(contextual_back("/articles", "DEMANDEUR", "https://audit.local/gestionnaire", "audit.local"),
                         "/gestion-reception")

    def test_role_boundaries(self):
        self.assertFalse(permitted_page("/gestionnaire", "DEMANDEUR"))
        self.assertFalse(permitted_page("/reporting", "GESTIONNAIRE"))
        self.assertFalse(permitted_page("/articles", "AGENT_PYMO"))
        self.assertFalse(permitted_page("/constats/espace-client", "AGENT_PYMO"))
        self.assertTrue(permitted_page("/caisserie/demandes", "CAISSERIE"))
        self.assertFalse(permitted_page("/devis-caisses/admin", "DEMANDEUR"))
        self.assertFalse(permitted_page("/agent-pymo/api/articles", "ADMIN"))

    def test_shell_injection_and_escape(self):
        nav = shell_html("ADMIN", "/articles", "csrf<test", "", "audit.local")
        self.assertIn("csrf&lt;test", nav)
        self.assertNotIn("csrf<test", nav)
        html = inject_shell('<!doctype html><html lang="fr"><head></head><body><main>Test</main></body></html>', nav, "/articles")
        self.assertIn('<body><nav id="esi-shell"', html)
        self.assertIn('/static/esi-shell.js?v=2', html)
        self.assertEqual(inject_shell(html, nav, "/articles"), html)

    def test_implicit_body(self):
        html = inject_shell('<html lang="fr"><meta charset="utf-8"><style>body{}</style><div class="card">Test</div>',
                            shell_html("ADMIN", "/admin/utilisateurs", "token", "", "audit.local"), "/admin/utilisateurs")
        self.assertIn('<body><nav id="esi-shell"', html)
        self.assertIn('<div class="card">Test</div>', html)


class NavAuthMatrix(unittest.TestCase):
    """Exécute le vrai garde d'authentification avec six identités fictives."""
    @classmethod
    def setUpClass(cls):
        import ast
        from pathlib import Path
        tree = ast.parse(Path(__file__).with_name('esi_auth.py').read_text())
        fn = next(node for node in ast.walk(tree) if isinstance(node, ast.FunctionDef) and node.name=='auth_before_request')
        fn.decorator_list=[]
        api = next(node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name=='is_esi_api')
        cls.auth_code = compile(ast.fix_missing_locations(ast.Module(body=[api,fn],type_ignores=[])), 'esi_auth.py', 'exec')

    def check(self, role, path, *, user_required=False):
        from types import SimpleNamespace
        from urllib.parse import quote, urlsplit
        import re
        user = {'profil':role,'email':'audit@example.invalid','id':'fixture','actif':True, 'changement_obligatoire':user_required} if role else None
        req=SimpleNamespace(path=path,method='GET',query_string=b'',full_path=path,headers={},host='audit.local')
        class Abort(Exception): pass
        def abort(code): raise Abort(code)
        env=dict(AUTH_ENABLED=True,request=req,g=SimpleNamespace(),current_user=lambda:user,forbidden=lambda:403,abort=abort,redirect=lambda url:('redirect',url),jsonify=lambda data:data,quote=quote,urlsplit=urlsplit,re=re)
        exec(self.auth_code,env)
        try: return env['auth_before_request']()
        except Abort as exc: return exc.args[0]

    def test_six_profile_homes(self):
        for role in ('ADMIN','GESTIONNAIRE','DEMANDEUR','OPERATEUR','CAISSERIE','AGENT_PYMO'):
            with self.subTest(role=role):
                self.assertIsNone(self.check(role,home_for(role)))
                self.assertIsNone(self.check(role,'/api/esi/me'))

    def test_operator_home_and_direct_links(self):
        self.assertEqual(self.check('OPERATEUR','/accueil'), ('redirect','/operateur/accueil'))
        for path in ('/operateur/accueil','/operateur','/constats','/qualite-terrain'):
            self.assertIsNone(self.check('OPERATEUR',path),path)
        self.assertEqual(self.check('OPERATEUR','/litiges'),403)
        self.assertEqual(self.check('CLIENT_PYMO','/operateur/accueil'),403)

    def test_access_denied(self):
        for role,path in (('DEMANDEUR','/gestionnaire'),('GESTIONNAIRE','/reporting'),('OPERATEUR','/articles'),('CAISSERIE','/gestionnaire'),('AGENT_PYMO','/articles')):
            with self.subTest(role=role,path=path): self.assertEqual(self.check(role,path),403)

    def test_expired_api_and_page(self):
        for path in ('/api/tickets','/agent-pymo/api/articles','/devis-caisses/api/config'):
            with self.subTest(path=path): self.assertEqual(self.check(None,path)[1],401)
        self.assertEqual(self.check(None,'/articles')[0],'redirect')
        self.assertIsNone(self.check(None,'/article/ESI-1')) # vérification de signature dans la route

    def test_password_change_required(self):
        self.assertEqual(self.check('DEMANDEUR','/articles',user_required=True),('redirect','/changer-mot-de-passe'))
        self.assertEqual(self.check('AGENT_PYMO','/agent-pymo/api/articles',user_required=True)[1],403)


class NavTrelloResponseTests(unittest.TestCase):
    """Exécute le vrai after_request avec des requêtes/réponses fictives, sans Trello."""
    def run_response(self, role='ADMIN', path='/agent-pymo/trello', method='POST', status=200, mimetype='text/html', csrf='fixture', streamed=False):
        import ast
        from pathlib import Path
        from types import SimpleNamespace
        tree = ast.parse(Path(__file__).with_name('esi_navigation.py').read_text())
        tree.body = [node for node in tree.body if not (isinstance(node, ast.ImportFrom) and node.module == 'flask')]
        req = SimpleNamespace(path=path, method=method, referrer='https://audit.local/agent-pymo', host='audit.local')
        env = dict(request=req, g=SimpleNamespace(esi_user={'profil':role} if role else None), session={'esi_csrf':csrf})
        exec(compile(tree,'esi_navigation.py','exec'),env)
        class App:
            def after_request(self,handler): self.handler=handler; return handler
        class Response:
            def __init__(self):
                self.status_code=status; self.mimetype=mimetype; self.direct_passthrough=False; self.is_streamed=streamed
                self.headers={}; self.data='<html><head></head><body><main>Résultat fictif Trello</main></body></html>'
            def get_data(self,as_text=False): return self.data
            def set_data(self,text): self.data=text
        app=App(); env['register_navigation'](app)
        return app.handler(Response())

    def test_diagnostic_result_success_and_error(self):
        for status in (200,503):
            with self.subTest(status=status):
                r=self.run_response(status=status)
                self.assertEqual(r.status_code,status)
                self.assertIn('id="esi-shell"',r.data)
                self.assertIn('Résultat fictif Trello',r.data)
                self.assertIn('href="/agent-pymo"',r.data)
                self.assertEqual(r.headers.get('Cache-Control'),'private, no-store')

    def test_post_restriction_not_broadened(self):
        for params in ({'role':'AGENT_PYMO'},{'role':None},{'csrf':''},{'path':'/agent-pymo/action/colisage'},{'status':403},{'mimetype':'application/json'},{'streamed':True}):
            with self.subTest(params=params): self.assertNotIn('id="esi-shell"',self.run_response(**params).data)

    def test_get_remains_supported(self):
        self.assertIn('id="esi-shell"',self.run_response(method='GET').data)


@unittest.skipUnless(Flask, "Flask non disponible dans cet environnement")
class NavFlaskTests(unittest.TestCase):
    def setUp(self):
        self.app = Flask(__name__)
        self.app.secret_key = "test-only"
        @self.app.before_request
        def fake_identity():
            g.esi_user = {"profil": "ADMIN"}
            session["esi_csrf"] = "test-only-token"
        @self.app.get("/articles")
        def article():
            return "<html><head></head><body>ok</body></html>"
        @self.app.get("/api/articles")
        def api():
            return {"ok": True}
        @self.app.get("/client-pymo")
        def client():
            return "<html><head></head><body>client</body></html>"
        @self.app.get("/operateur")
        def scanner():
            return "<html><head></head><body>scan</body></html>"
        register_navigation(self.app)
        self.client = self.app.test_client()

    def test_internal(self):
        r = self.client.get("/articles")
        self.assertIn(b'id="esi-shell"', r.data)
        self.assertEqual(r.headers["Cache-Control"], "private, no-store")

    def test_excluded_pages_and_api(self):
        for path in ("/api/articles", "/client-pymo", "/operateur"):
            self.assertNotIn(b'id="esi-shell"', self.client.get(path).data)

    def test_error(self):
        r = self.client.get("/inconnue")
        self.assertEqual(r.status_code, 404)
        self.assertIn(b'id="esi-shell"', r.data)


@unittest.skipUnless(Flask, "Flask non disponible dans cet environnement")
class NavLogoutFlaskTests(unittest.TestCase):
    def test_real_logout(self):
        from unittest.mock import patch
        import esi_auth
        app=Flask(__name__)
        with patch.object(esi_auth,'AUTH_ENABLED',True), patch.dict('os.environ',{'ESI_SESSION_SECRET':'test-fixture-no-production-secret-0000'}):
            esi_auth.register_security(app,lambda *a,**kw:[],lambda *_:None)
            register_navigation(app)
            client=app.test_client()
            with client.session_transaction() as s:
                s['esi_uid']='fixture';s['esi_csrf']='fixture-csrf'
            denied=client.post('/logout',data={'csrf':'wrong'})
            self.assertEqual(denied.status_code,403)
            with client.session_transaction() as s:self.assertEqual(s['esi_uid'],'fixture')
            done=client.post('/logout',data={'csrf':'fixture-csrf'})
            self.assertEqual(done.status_code,302)
            self.assertEqual(done.headers['Location'],'/login')
            with client.session_transaction() as s:self.assertNotIn('esi_uid',s);self.assertNotIn('esi_csrf',s)


if __name__ == "__main__":
    unittest.main()
