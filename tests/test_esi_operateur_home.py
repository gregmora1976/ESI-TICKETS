import ast
import unittest
from pathlib import Path
from urllib.parse import urlsplit
from html.parser import HTMLParser

ROOT=Path(__file__).resolve().parents[1]
try:
    from esi_operateur_home import operator_next_path
except ImportError:
    tree=ast.parse((ROOT/'esi_operateur_home.py').read_text())
    fn=next(n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name=='operator_next_path')
    env={'urlsplit':urlsplit,'HOME':'/operateur/accueil'}
    exec(compile(ast.Module(body=[fn],type_ignores=[]),'esi_operateur_home.py','exec'),env)
    operator_next_path=env['operator_next_path']

class MenuParser(HTMLParser):
    def __init__(self):
        super().__init__();self.actions=[]
    def handle_starttag(self,tag,attrs):
        attrs=dict(attrs)
        if tag=='a' and attrs.get('class')=='operator-action':self.actions.append(attrs['href'])

class OperatorHomeTests(unittest.TestCase):
    def test_exact_three_destinations(self):
        parser=MenuParser();parser.feed((ROOT/'templates/operateur_accueil.html').read_text())
        self.assertEqual(parser.actions,['/operateur','/constats','/qualite-terrain'])
    def test_mobile_anomaly_labels_and_shared_theme(self):
        for name in ('operateur_accueil','operateur_identification','qualite_terrain','packing_operator'):
            source=(ROOT/'templates'/f'{name}.html').read_text()
            self.assertIn('/static/esi-terrain-mobile.css',source)
        home=(ROOT/'templates'/'operateur_accueil.html').read_text()
        scan=(ROOT/'templates'/'packing_operator.html').read_text()
        for source in (home,scan):
            self.assertIn('Signaler une anomalie',source)
        theme=(ROOT/'static'/'esi-terrain-mobile.css').read_text()
        self.assertIn('background:var(--terrain-navy)!important',theme)
        self.assertIn('border-radius:0!important',theme)
        self.assertIn('width:60px!important;height:35px!important',theme)
        partial=(ROOT/'templates'/'terrain_header.html').read_text()
        self.assertIn('id="esiTerrainHeader"',partial)
        for name in ('operateur_accueil','operateur_identification','qualite_terrain','packing_operator'):
            source=(ROOT/'templates'/f'{name}.html').read_text()
            self.assertLess(source.index('terrain_header('),source.index('<main>'))
        self.assertIn('terrainHeaderName',scan)
    def test_login_default(self):
        for path in ('/accueil','/','/demandeur','/litiges','https://external.invalid'):
            self.assertEqual(operator_next_path(path),'/operateur/accueil')
    def test_direct_scans_and_work_routes(self):
        for path in ('/operateur?packing=ESI-123','/article/ESI-123?k=test','/pre-packing/TEST?k=test','/constats','/qualite-terrain','/operateur/accueil'):
            self.assertEqual(operator_next_path(path),path)

if __name__=='__main__':unittest.main()
