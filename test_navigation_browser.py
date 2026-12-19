"""Recette des vrais gabarits ESI sur données fictives, sans accès à Supabase.
Usage : python test_navigation_browser.py ; --render-only pour Jinja + syntaxe JS.
"""
import ast
import json
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace
from urllib.parse import urlsplit, urlencode
from html.parser import HTMLParser
from jinja2 import Environment, FileSystemLoader, select_autoescape

ROOT=Path(__file__).parent
# Le second répertoire est facultatif : il n'existe que dans la copie d'audit locale.
BASE=ROOT if (ROOT/'app.py').exists() else ROOT.parent/'esi-nav-phase1'
ORIGINAL=ROOT if (ROOT/'templates/demandeur.html').exists() else ROOT.parent/'esi-audit'
ENV=Environment(loader=FileSystemLoader([str(ROOT/'templates'),str(BASE/'templates'),str(ORIGINAL/'templates')]),autoescape=select_autoescape())

def url_for(name,**kwargs):
    if name=='static': return '/static/'+kwargs['filename']
    names={'agent_pymo.arrival_queue':'/agent-pymo/receptions','agent_pymo.constat_receptions':'/agent-pymo/constats/receptions','agent_pymo.arrival_receive':'/agent-pymo/receptions','agent_pymo.detail':'/agent-pymo/avis','constats.portal':'/constats/espace-client','constats.detail':'/constats/detail','constats.objects':'/constats/objets','client_pymo.home':'/client-pymo','client_pymo.articles':'/client-pymo/articles','client_pymo.constats':'/client-pymo/constats'}
    return names.get(name,'/'+name.replace('.','/'))+('?' + urlencode(kwargs) if kwargs else '')
ENV.globals.update(url_for=url_for)
# Charger les fonctions pures du fichier même sans Flask installé.
nav_tree=ast.parse((ROOT/'esi_navigation.py').read_text())
nav_tree.body=[n for n in nav_tree.body if not (isinstance(n,ast.ImportFrom) and n.module=='flask')]
NAV={};exec(compile(nav_tree,'esi_navigation.py','exec'),NAV)
app_tree=ast.parse((BASE/'app.py').read_text())
INLINE=next(n.value.value for n in app_tree.body if isinstance(n,ast.Assign) and any(isinstance(t,ast.Name) and t.id=='GESTIONNAIRE_ARTICLES_LIES_JS' for t in n.targets))
TEMPLATES={'/demandeur':'demandeur.html','/gestionnaire':'gestionnaire.html','/gestion-reception':'gestion_reception.html','/reception':'reception.html','/articles':'articles.html','/gestion-packing':'gestion_packing.html','/operateur':'packing_operator.html','/caisserie':'caisserie_module/caisserie.html','/caisserie/demandes':'gestionnaire.html','/caisserie/planning':'caisserie_module/planning.html','/agent-pymo':'agent_pymo.html','/constats':'constats.html'}
SCENARIOS=[('DEMANDEUR',1366,768,['/demandeur','/gestion-reception','/articles']),('GESTIONNAIRE',1366,768,['/gestionnaire','/articles']),('ADMIN',1280,720,['/demandeur','/gestionnaire','/reception','/articles']),('OPERATEUR',390,844,['/operateur','/constats']),('CAISSERIE',1024,768,['/caisserie','/caisserie/demandes','/caisserie/planning']),('AGENT_PYMO',768,1024,['/agent-pymo','/constats']),('DEMANDEUR',390,844,['/demandeur','/articles'])]

def render(role,path,referrer=''):
    ctx=dict(g=SimpleNamespace(esi_user={'profil':role,'email':'audit@example.invalid','nom':'Test','prenom':'Agent'}),caisserie=path=='/caisserie/demandes',csrf='fixture-'+role,session={'esi_csrf':'fixture-'+role},operator=role=='OPERATEUR' if path=='/constats' else 'Agent Test',actions={'supplier':'Réception caisse fournisseur','load':'Chargement','pack':'Emballage','vault':'Mise au coffre ESI'},account_id='audit-'+role,can_return=role!='OPERATEUR',view='home',user_name='Agent Test',today='2026-12-19',arrivals=[],pickups=[],recent=[],tasks=[],planning_error=False,tasks_error=False,reports=[],prefill=dict(dossier='',client='PYMO' if role=='AGENT_PYMO' else '',titre='',target_esi=''),caisserie_db_ready=True)
    html=ENV.get_template(TEMPLATES[path]).render(**ctx)
    if path in ('/gestionnaire','/caisserie/demandes'):html=html.replace('</body>','<script>'+INLINE+'</script></body>')
    html=html.replace('</head>','<link rel="stylesheet" href="/static/esi-block-outline.css?v=1"><link rel="stylesheet" href="/static/esi-visual-theme.css?v=1"></head>')
    if path not in ('/operateur',) and not(path.startswith('/caisserie') and path!='/caisserie/demandes') and 'esi-navigation.js' not in html:
        html=html.replace('</head>','<link rel="stylesheet" href="/static/esi-navigation.css?v=2"><script defer src="/static/esi-navigation.js?v=2"></script></head>')
    if path!='/operateur':html=NAV['inject_shell'](html,NAV['shell_html'](role,path,'fixture-'+role,referrer,'audit.local'),path)
    return html

class Scripts(HTMLParser):
    def __init__(self):super().__init__();self.active=False;self.scripts=[]
    def handle_starttag(self,tag,attrs):
        if tag=='script' and not dict(attrs).get('src') and dict(attrs).get('type','text/javascript') in ('text/javascript','application/javascript','module'):self.active=True;self.scripts.append('')
    def handle_endtag(self,tag):
        if tag=='script':self.active=False
    def handle_data(self,data):
        if self.active:self.scripts[-1]+=data

def render_checks():
    count=0;scripts=0
    for role,_,_,paths in SCENARIOS:
        for path in paths:
            html=render(role,path);count+=1
            parser=Scripts();parser.feed(html)
            if path!='/operateur':assert 'id="esi-shell"' in html,(role,path)
            for js in parser.scripts:
                if js.strip():subprocess.run(['node','--check','-'],input=js,text=True,check=True,capture_output=True);scripts+=1
    print(f'{count} rendus réels et {scripts} scripts valides.',flush=True)

def browser_checks():
    from playwright.sync_api import sync_playwright
    try: from mimetypes import guess_type
    except ImportError: raise
    count=0;layout_notes=[]
    with sync_playwright() as pw:
        browser=pw.chromium.launch(headless=True)
        for role,width,height,paths in SCENARIOS:
            ctx=browser.new_context(viewport={'width':width,'height':height});page=ctx.new_page();expired=[False];logout_requests=[]
            def intercept(route):
                request=route.request;u=urlsplit(request.url);path=u.path
                if u.hostname!='audit.local':return route.abort()
                if path.startswith('/static/'):
                    file=next((base/path.lstrip('/') for base in (ROOT,BASE,ORIGINAL) if (base/path.lstrip('/')).is_file()),None)
                    return route.fulfill(path=file,content_type=guess_type(str(file))[0] or 'application/octet-stream') if file else route.fulfill(status=404,body='fixture')
                if path=='/logout':
                    logout_requests.append((request.method,request.post_data or ''))
                    # Interception locale : vérifier le POST. La vraie redirection et
                    # l'effacement de session font l'objet d'un test Flask distinct.
                    return route.fulfill(content_type='text/html; charset=utf-8',body='<html><head><meta charset="utf-8"></head><body><main id="fixture-logout">Déconnexion fictive</main></body></html>')
                if path=='/login':return route.fulfill(content_type='text/html',body='<html><h1>Connexion fictive</h1></html>')
                if path in TEMPLATES:return route.fulfill(content_type='text/html',body=render(role,path,request.headers.get('referer','')))
                if '/api/' in path:
                    if expired[0]:return route.fulfill(status=401,content_type='application/json',body='{"error":"Connexion requise"}')
                    if path=='/api/esi/me':data={'enabled':True,'email':'audit@example.invalid','profil':role,'csrf':'fixture-'+role}
                    elif path in ('/api/tickets','/api/articles') or 'referentiels' in path:data=[]
                    else:data={'ok':True,'items':[],'articles':[]}
                    return route.fulfill(content_type='application/json',body=json.dumps(data))
                return route.fulfill(content_type='text/html',body='<html><h1>Page fictive</h1></html>')
            ctx.route('**/*',intercept)
            for path in paths:
                page.goto('http://audit.local'+path,wait_until='domcontentloaded');count+=1
                if path=='/operateur':
                    assert page.locator('#esi-shell').count()==0
                    assert page.locator('form[action="/logout"]').count()>0
                    continue
                nav=page.locator('#esi-shell');nav.wait_for(state='visible');assert nav.locator('.esi-shell-home').get_attribute('href')==NAV['home_for'](role),(role,path)
                assert nav.locator('.esi-shell-exit').is_visible(),(role,path)
                if path!=NAV['home_for'](role):assert nav.locator('.esi-shell-back').is_visible(),(role,path)
                box=nav.bounding_box();assert box and box['x']>=-1 and box['width']<=width+1,(path,width,box)
                # Mesure du débordement de la page : diagnostic, pas de fausse validation des tableaux larges.
                overflow=page.evaluate('document.documentElement.scrollWidth - innerWidth')
                if overflow>2:layout_notes.append((role,path,width,overflow))
                if path!=NAV['home_for'](role):
                    back=nav.locator('.esi-shell-back');target=back.get_attribute('href');back.click();page.wait_for_url('**'+target)
                if urlsplit(page.url).path!='/operateur':
                    page.locator('#esi-shell .esi-shell-home').click();page.wait_for_url('**'+NAV['home_for'](role))
                print(f'OK navigation {role} {width} {path}',flush=True)
            if role!='OPERATEUR':
                expired[0]=True;page.evaluate("fetch('/api/esi/me').then(r=>r.status)");page.locator('#esi-shell-expired').wait_for(state='visible')
                page.locator('#esi-shell-logout button').click();page.wait_for_url('**/logout',timeout=8000)
                assert logout_requests and logout_requests[-1][0]=='POST' and 'csrf=fixture-' in logout_requests[-1][1],(role,logout_requests)
                page.locator('#fixture-logout').wait_for(state='visible',timeout=8000)
            ctx.close()
        browser.close()
    print(f'{count} pages naviguées sur Chromium (six profils, trois formats). Débordements relevés : {layout_notes}',flush=True)

if __name__=='__main__':
    render_checks()
    if '--render-only' not in sys.argv:browser_checks()
