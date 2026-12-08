import unittest
from io import BytesIO

from pypdf import PdfReader

from esi_devis.fiche_objet import generate_pdf, apply_dimensions
from esi_devis.matrice_caisses.integration_2026 import legacy
from esi_devis.matrice_caisses.objet1 import Objet1Inputs, options_objet1


class FicheObjet1(unittest.TestCase):
    def result(self, kind, cuvette=False):
        inputs = Objet1Inputs(
            longueur_cm=100, largeur_cm=60, hauteur_cm=80,
            type_calage=kind, nombre_calages=2,
            cuvette_au_dessus='Oui' if cuvette else 'Non',
        )
        data = {'type_mousse': 'PU', 'type_mousse_calage': 'Stratocell 35 Kg'}
        if cuvette:
            data.update(cuvette_longueur=100, cuvette_largeur=60, cuvette_hauteur=12)
        return legacy('Objet 1', inputs, data, {})

    def test_all_calage_options(self):
        for kind in options_objet1()['type_calage']:
            with self.subTest(kind=kind):
                result = self.result(kind)
                f = result['fabrication_objet1']
                self.assertEqual(f['dimensions'], [100, 60, 80])
                self.assertEqual(dict((k, v) for k, _, v in f['calage'])['C33'], kind)
                self.assertEqual(len(PdfReader(BytesIO(generate_pdf({}, result, {}, {}))).pages), 1)

    def test_cuvette_and_pdf_only_edits(self):
        result = self.result('Bancs ouverts', cuvette=True)
        f = result['fabrication_objet1']
        self.assertEqual(f['cuvette'], [108.5, 68.5, 12])
        self.assertEqual(dict((k, v) for k, _, v in f['calage'])['C100'].strip(), 'Stratocell 50 mm')
        pdf = generate_pdf({}, result, {'esi': 'ESI 1256', 'inventaire': 'INV 852'}, {'C33': 'Bancs sur mesure', 'C36': ''})
        text = PdfReader(BytesIO(pdf)).pages[0].extract_text()
        self.assertIn('Bancs sur mesure', text)
        self.assertIn('ESI 1256 / INV 852', text)
        self.assertIn('Cuvette intérieure', text)
        self.assertEqual(f['calage'][0][2], 'Bancs ouverts')
        with self.assertRaises(ValueError):
            generate_pdf({}, result, {}, {'C31': '999'})

    def test_observations_calage(self):
        for cuvette in (False, True):
            result = self.result('Bancs ouverts', cuvette=cuvette)
            pdf = generate_pdf({}, result, {'observations_calage': 'Proteger les angles\nCaler sans pression', 'observations': 'Fabrication distincte'}, {})
            pages = PdfReader(BytesIO(pdf)).pages
            self.assertEqual(len(pages), 1)
            text = pages[0].extract_text()
            for expected in ('Proteger les angles', 'Caler sans pression', 'Fabrication distincte'):
                self.assertIn(expected, text)
            with self.assertRaises(ValueError):
                generate_pdf({}, result, {'observations_calage': 'a' * 1201}, {})

    def test_manual_dimensions(self):
        original = self.result('Bancs ouverts')
        updated = apply_dimensions(original, {'dimensions_interieures_longueur': 130.25, 'dimensions_exterieures_longueur': 150})
        self.assertEqual(updated['dimensions_exterieures_longueur'], 150)
        self.assertEqual(updated['poids_caisse'], original['poids_caisse'])
        text = PdfReader(BytesIO(generate_pdf({}, updated, {}, {}))).pages[0].extract_text()
        self.assertIn('130,25', text)
        self.assertIn('150', text)
        self.assertNotIn('CONTRÔLE QUALITÉ', text)
        with self.assertRaises(ValueError):
            apply_dimensions(original, {'dimensions_interieures_longueur': 1})
        with self.assertRaises(ValueError):
            apply_dimensions(original, {'dimensions_exterieures_longueur': 'nan'})
