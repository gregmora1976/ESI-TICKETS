import unittest
from io import BytesIO
from math import ceil
from pypdf import PdfReader
from esi_devis import app, fiche_caisse, fiche_mrt, fiche_t26
from esi_devis.fiche_objet import apply_dimensions

BASE=dict(longueur_cm=100,epaisseur_cm=5,hauteur_cm=100,type_calage='Sous verre 2 faces',type_isolant='Aucun')

class FichesHarmonisees(unittest.TestCase):
    def test_pdf_et_dimensions(self):
        for sheet,data,mod in [('T1',BASE,fiche_caisse),('MRT',dict(BASE,mode_dimensions="Dimensions de l'oeuvre"),fiche_mrt),('T1-T6',dict(oeuvres=[BASE]*6,type_isolant='Aucun'),fiche_t26)]:
            with self.subTest(sheet=sheet):
                original=app.calculate_sheet(sheet,data)
                dims={k:round(v,2) for k,v in original.items() if k.startswith(('dimensions_interieures_','dimensions_exterieures_'))}
                dims['dimensions_exterieures_longueur']=ceil(dims['dimensions_exterieures_longueur'])+10
                result=apply_dimensions(original,dims)
                self.assertEqual(result['poids_caisse'],original['poids_caisse'])
                self.assertEqual(result['dimensions_exterieures_longueur'],dims['dimensions_exterieures_longueur'])
                result.update(prix_achat=987654,prix_cession=987655)
                info={'observations_calage':'Proteger les angles\nNe pas comprimer la mousse','observations':'Fabrication distincte'}
                def generate(info):
                    return mod.generate_pdf(data,result,info) if sheet=='T1' else mod.generate_pdf(data,result,info,{})
                pages=PdfReader(BytesIO(generate(info))).pages
                self.assertEqual(len(pages),1)
                text=pages[0].extract_text()
                for expected in ['Proteger les angles','Ne pas comprimer la mousse','Fabrication distincte',str(dims['dimensions_exterieures_longueur'])]:self.assertIn(expected,text)
                for excluded in ['CONTRÔLE QUALITÉ','987654','987655']:self.assertNotIn(excluded,text)
                with self.assertRaises(ValueError):generate({'observations_calage':'x'*1201})
                with self.assertRaises(ValueError):apply_dimensions(original,{'dimensions_interieures_longueur':1})

    def test_mrt_existant_validation(self):
        result={'fabrication_mrt':{'B19':'Dimensions ext MRT existant'}, **{'dimensions_'+k+'_'+a:v for k,v in [('interieures',100),('exterieures',110)] for a in ('longueur','epaisseur','hauteur')}}
        self.assertEqual(apply_dimensions(result,{'dimensions_interieures_longueur':105})['dimensions_interieures_longueur'],105)
        with self.assertRaises(ValueError):apply_dimensions(result,{'dimensions_interieures_longueur':111})
