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
        self.assertEqual(home_for("OPERATEUR"), "/operateur")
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
        self.assertIn('/static/esi-shell.js?v=1', html)
        self.assertEqual(inject_shell(html, nav, "/articles"), html)

    def test_implicit_body(self):
        html = inject_shell('<html lang="fr"><meta charset="utf-8"><style>body{}</style><div class="card">Test</div>',
                            shell_html("ADMIN", "/admin/utilisateurs", "token", "", "audit.local"), "/admin/utilisateurs")
        self.assertIn('<body><nav id="esi-shell"', html)
        self.assertIn('<div class="card">Test</div>', html)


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


if __name__ == "__main__":
    unittest.main()
