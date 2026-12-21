"""Non-regression tests for the client PYMO demand preview (no live services)."""
import ast
import os
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from jinja2 import Environment, FileSystemLoader, select_autoescape
from client_pymo_demands import FIELDS, TABLE, STATUS_LABEL, get_demand, list_demands, public_demand

ROOT = Path(__file__).resolve().parent
KEY = "aWnnRmA6"
ROW = {
    "board_key": KEY, "ticket_no": 42, "status": "a_faire",
    "title": "Manutention", "description": "<script>alert(1)</script>",
    "priority": 2, "kind": "Manutention",
    "due_at": "2026-12-21T11:00:00+00:00",
    "references_detected": ["DIV 123"], "labels": ["Urgent"],
    "attachment_count": 2, "card_id": "private-card",
    "card_url": "https://trello.com/c/private", "agent_name": "Interne",
    "sync_error": "secret", "revision": 8, "source_list": "private-list",
}


def search_filter(fields, term):
    # Same production helper, isolated from Flask's runtime dependencies.
    tree = ast.parse((ROOT / "client_pymo.py").read_text(encoding="utf-8"))
    function = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "_search_filter")
    namespace = {}
    exec(compile(ast.Module(body=[function], type_ignores=[]), "<search-filter>", "exec"), namespace)
    return namespace["_search_filter"](fields, term)


class ClientDemands(unittest.TestCase):
    def setUp(self):
        env = patch.dict(os.environ, {"TRELLO_BOARD_ID": KEY, "TRELLO_ENABLED": "false"})
        env.start()
        self.addCleanup(env.stop)
        self.calls = []
        self.rows = [ROW]

    def db(self, table, params):
        self.calls.append((table, params))
        return self.rows

    def test_projection_and_privacy(self):
        item = public_demand(ROW, KEY)
        self.assertEqual(item["reference"], "TR-PYMO-0042")
        self.assertEqual(item["due"], "21/12/2026 · 12:00")
        self.assertEqual(item["status_label"], "À faire")
        for private in ("board_key", "card_id", "card_url", "agent_name", "sync_error", "revision", "source_list"):
            self.assertNotIn(private, item)
        self.assertNotIn("card_url", FIELDS)
        self.assertIsNone(public_demand(dict(ROW, board_key="other"), KEY))
        self.assertIsNone(public_demand(dict(ROW, status="invalid"), KEY))

    def test_list_scoped_filter_pagination_dedup(self):
        self.rows = [ROW, ROW, dict(ROW, board_key="other"), dict(ROW, status="termine")]
        records, more = list_demands(self.db, "a_faire", 'x"),status.eq.termine,("', 2, search_filter)
        self.assertEqual(len(records), 1)
        self.assertFalse(more)
        table, query = self.calls[0]
        self.assertEqual(table, TABLE)
        self.assertEqual(query["board_key"], "eq." + KEY)
        self.assertEqual(query["status"], "eq.a_faire")
        self.assertEqual(query["offset"], 50)
        self.assertEqual(query["limit"], 51)
        self.assertIn(r'\"', query["or"])
        self.assertNotIn("card_url", query["select"])
        self.rows = [dict(ROW, ticket_no=n) for n in range(1,52)]
        records, more = list_demands(self.db, "a_faire", "", 1, search_filter)
        self.assertEqual(len(records), 50)
        self.assertTrue(more)

    def test_exact_ref_and_detail(self):
        records, _ = list_demands(self.db, "a_faire", "TR-PYMO-0042", 1, search_filter)
        self.assertEqual(self.calls[-1][1]["ticket_no"], "eq.42")
        self.assertEqual(get_demand(self.db, 42)["ticket_no"], 42)
        self.assertEqual(self.calls[-1][1]["board_key"], "eq." + KEY)
        self.assertIsNone(get_demand(self.db, 43))
        self.assertIsNone(get_demand(self.db, 0))
        self.rows = [dict(ROW, board_key="other")]
        self.assertIsNone(get_demand(self.db, 42))

    def test_missing_board_fails_closed(self):
        with patch.dict(os.environ, {"TRELLO_BOARD_ID": ""}):
            with self.assertRaises(Exception):
                list_demands(self.db, "a_faire", "", 1, search_filter)
        self.assertFalse(self.calls)

    def test_status_comes_from_esi_not_trello(self):
        for state, label in STATUS_LABEL.items():
            item = public_demand(dict(ROW, status=state, observed_list_id="old", sync_state="error"), KEY)
            self.assertEqual(item["status_label"], label)

    def test_template_and_read_only_guard(self):
        env = Environment(loader=FileSystemLoader(ROOT / "templates"), autoescape=select_autoescape(("html",)))
        env.globals["url_for"] = lambda endpoint, **kw: "/" + endpoint + "/" + str(kw.get("ticket_no", ""))
        template = env.get_template("client_pymo.html")
        g = SimpleNamespace(esi_user=SimpleNamespace(profil="DEMANDEUR"))
        home = template.render(view="home", g=g)
        self.assertIn("Mes demandes", home)
        self.assertIn("Constats d’état", home)
        self.assertIn("Articles", home)
        item = public_demand(ROW, KEY)
        listing = template.render(view="demandes", records=[item], status="a_faire", statuses=STATUS_LABEL,
                                  page=1, q="", has_next=False, unavailable=False, g=g)
        detail = template.render(view="demande", demand=item, g=g)
        for html in (listing, detail):
            self.assertIn("TR-PYMO-0042", html)
            self.assertIn("Manutention", html)
            self.assertNotIn('method="post"', html)
            self.assertNotIn("private-card", html)
            self.assertNotIn("https://trello.com/c/private", html)
        self.assertIn("&lt;script&gt;", detail)
        self.assertNotIn("<script>alert(1)</script>", detail)
        self.assertIn("ne sont pas encore consultables", detail)
        tree = ast.parse((ROOT / "client_pymo.py").read_text(encoding="utf-8"))
        guard = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "internal_preview_only")
        self.assertIn("('ADMIN', 'DEMANDEUR', 'CLIENT_PYMO')", ast.unparse(guard))
        self.assertIn("abort(405)", ast.unparse(guard))
        for name in ("demandes", "demande_detail"):
            route = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == name)
            self.assertTrue(ast.unparse(route.decorator_list[0]).startswith("bp.get("))


if __name__ == "__main__":
    unittest.main()

