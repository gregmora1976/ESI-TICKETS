"""Regression tests for the PYMO Trello role matrix, without live services."""
import ast
import sys
import types
import unittest
from pathlib import Path
from unittest.mock import patch
from jinja2 import Environment, FileSystemLoader

ROOT = Path(__file__).resolve().parent
TREE = ast.parse((ROOT / "agent_pymo.py").read_text())
ROLES = ("DEMANDEUR", "GESTIONNAIRE", "AGENT_PYMO", "ADMIN", "OPERATEUR", None)


class Forbidden(Exception):
    pass


class TrelloAccess(unittest.TestCase):
    def setUp(self):
        self.role = None
        self.enabled = True
        def abort(code):
            raise Forbidden(code)
        namespace = {"user": lambda: {"profil": self.role}, "abort": abort}
        selected = [node for node in TREE.body if (
            isinstance(node, ast.Assign) and any(
                isinstance(t, ast.Name) and t.id in ("ROLES", "TRELLO_MANAGERS")
                for t in node.targets)
            ) or isinstance(node, ast.FunctionDef) and node.name == "trello_role"]
        exec(compile(ast.Module(body=selected, type_ignores=[]), "<guard>", "exec"), namespace)
        self.guard = namespace["trello_role"]
        self.env = Environment(loader=FileSystemLoader(ROOT / "templates"), autoescape=True)
        self.env.globals["url_for"] = lambda endpoint, **kw: "/" + endpoint
        self.env.filters["trello_due"] = str

    def test_role_matrix(self):
        with patch.dict(sys.modules, {"pymo_trello_workflow": types.SimpleNamespace(enabled=lambda: self.enabled)}):
            for role in ROLES:
                self.role = role
                for write in (False, True):
                    with self.subTest(role=role, write=write):
                        manager = role in ("GESTIONNAIRE", "AGENT_PYMO", "ADMIN")
                        if manager or role == "DEMANDEUR" and not write:
                            self.assertEqual(self.guard(write=write), manager)
                        else:
                            with self.assertRaises(Forbidden):
                                self.guard(write=write)
                self.enabled = False
                with self.assertRaises(Forbidden):
                    self.guard()
                self.enabled = True

    def test_mutation_routes_guarded(self):
        for name in ("trello_import", "trello_act", "trello_install_hook"):
            route = next(n for n in TREE.body if isinstance(n, ast.FunctionDef) and n.name == name)
            self.assertEqual(ast.unparse(route.body[0]), "trello_role(write=True)")
        route = next(n for n in TREE.body if isinstance(n, ast.FunctionDef) and n.name == "trello_install_hook")
        self.assertIn("user().get('profil') != 'ADMIN'", ast.unparse(route.body[1]))

    def test_home_link(self):
        for role in ROLES[:4]:
            html = self.env.get_template("agent_pymo.html").render(
                view="home", g=types.SimpleNamespace(esi_user=types.SimpleNamespace(profil=role)),
                trello_work_enabled=True, arrivals=[], pickups=[], csrf="test")
            self.assertIn('class="pymo-trello-entry"', html)
            self.assertIn(("Consulter" if role == "DEMANDEUR" else "Traiter") + " les demandes transmises", html)

    def test_work_interface(self):
        for can_manage in (False, True):
            for status in ("a_faire", "en_cours", "termine"):
                for write_enabled in (False, True):
                    with self.subTest(can_manage=can_manage, status=status, write_enabled=write_enabled):
                        labels = {"a_faire": "À faire", "en_cours": "En cours", "termine": "Terminé"}
                        card = dict(status=status, title="Test réception", description="Test détail",
                            kind="Réception", references_detected=["100530"], ticket_no=1, priority=2,
                            due_at=None, attachment_count=1, agent_name="Test", sync_state="error",
                            observed_list_id="a", synced_list_id="b", source_list_id="a",
                            source_list="Demandes", labels=[], card_url="https://trello.com/c/test",
                            revision=1, card_id="test")
                        html = self.env.get_template("agent_pymo_trello_work.html").render(
                            trello_can_manage=can_manage, trello_write_enabled=write_enabled,
                            trello_cards=[card], trello_counts={k: int(k == status) for k in labels},
                            trello_status=labels, trello_tab=status, trello_kinds=["Réception"], csrf="test", trello_latest=1, g=types.SimpleNamespace(esi_user=types.SimpleNamespace(profil="GESTIONNAIRE" if can_manage else "DEMANDEUR")))
                        self.assertIn("Test réception", html)
                        self.assertIn("Voir le détail", html)
                        self.assertEqual('<form method="post"' in html, can_manage)
                        self.assertEqual('value="advance"' in html, can_manage and status != "termine")
                        self.assertEqual('value="qualify"' in html, can_manage and status != "termine")
                        self.assertEqual('value="retry"' in html, can_manage and write_enabled)
                        self.assertEqual("Ouvrir Réception" in html, can_manage and status != "termine")
                        self.assertEqual("Actualiser la consultation" in html, not can_manage)


if __name__ == "__main__":
    unittest.main()
