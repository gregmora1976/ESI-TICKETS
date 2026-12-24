"""Reporting templates: preserve navigation, behavior and the Demandeur-style header."""
import ast
import re
import unittest
from pathlib import Path
from html.parser import HTMLParser
from jinja2 import Environment, FileSystemLoader, select_autoescape

ROOT=Path(__file__).resolve().parents[1]
ENV=Environment(loader=FileSystemLoader(ROOT/'templates'),autoescape=select_autoescape())
ACCOUNT={"id":"test","prenom":"Agent","nom":"Test","email":"audit@example.invalid","profil":"ADMIN"}
FIXTURE=dict(g={"esi_user":ACCOUNT})

class LinkParser(HTMLParser):
    def __init__(self):
        super().__init__();self.links=[]
    def handle_starttag(self,tag,attrs):
        if tag=="a":
            href=dict(attrs).get("href")
            if href:self.links.append(href)

class ReportingTheme(unittest.TestCase):
    def test_home_destinations_and_header(self):
        html=ENV.get_template("reporting_home.html").render(**FIXTURE)
        links=LinkParser();links.feed(html)
        self.assertEqual({x for x in links.links if x.startswith("/reporting/")},{
            "/reporting/aller-voir","/reporting/devis","/reporting/caisse","/reporting/utilisateurs",
            "/reporting/stockage","/reporting/scans-caisses","/reporting/qualite"})
        self.assertIn("/administrateur",links.links)
        self.assertEqual(html.count('class="report-card future"'),3)
        self.assertIn('Agent Test',html)
        self.assertLess(html.index('id="reporting-header"'),html.index('<main'))
    def test_route_and_theme_isolation(self):
        tree=ast.parse((ROOT/"app.py").read_text())
        route=next(n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name=="reporting_page")
        self.assertIn("reporting_home.html",ast.unparse(route))
        nav=ast.parse((ROOT/"esi_navigation.py").read_text())
        fn=next(n for n in nav.body if isinstance(n,ast.FunctionDef) and n.name=="style_screen")
        env={"re":re}
        exec(compile(ast.Module(body=[fn],type_ignores=[]),"esi_navigation.py","exec"),env)
        new='<html><body data-esi-visual-pilot="reporting"></body></html>'
        old='<html><head></head><body></body></html>'
        self.assertEqual(env["style_screen"](new,"report",{}),new)
        self.assertIn("esi-workspace.css",env["style_screen"](old,"report",{}))
        css=(ROOT/"static/reporting-home.css").read_text()
        self.assertIn("--r-navy:#172e43",css)
        self.assertIn("width:60px!important;height:35px!important",css)

if __name__=="__main__":unittest.main()
