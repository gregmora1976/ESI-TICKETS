"""Browser visual check for Reporting home, with real navigation and common theme."""
import ast
from pathlib import Path
from urllib.parse import urlparse
from jinja2 import Environment, FileSystemLoader, select_autoescape

ROOT=Path(__file__).resolve().parents[1]
ENV=Environment(loader=FileSystemLoader(ROOT/'templates'),autoescape=select_autoescape())
account={"id":"test","prenom":"Agent","nom":"Test","email":"audit@example.invalid","profil":"ADMIN"}
nav_tree=ast.parse((ROOT/"esi_navigation.py").read_text())
nav_tree.body=[n for n in nav_tree.body if not (isinstance(n,ast.ImportFrom) and n.module=="flask")]
NAV={}
exec(compile(nav_tree,"esi_navigation.py","exec"),NAV)


def render():
    html=ENV.get_template("reporting_home.html").render(g={"esi_user":account})
    html=NAV["inject_shell"](html,NAV["shell_html"]("ADMIN","/reporting","fixture","http://esi.test/administrateur","esi.test"),"/reporting")
    html=NAV["style_screen"](html,"report",account)
    extra='<link rel="stylesheet" href="/static/esi-block-outline.css"><link rel="stylesheet" href="/static/esi-visual-theme.css">'
    return html.replace("</head>",extra+"</head>")


def run():
    from playwright.sync_api import sync_playwright
    html=render()
    with sync_playwright() as pw:
        browser=pw.chromium.launch(headless=True)
        for width,columns in ((390,1),(800,2),(1440,3)):
            page=browser.new_page(viewport={"width":width,"height":920})
            def route(r):
                u=urlparse(r.request.url)
                if u.hostname!="esi.test":return r.abort()
                if u.path=="/reporting":return r.fulfill(content_type="text/html; charset=utf-8",body=html)
                if u.path.startswith("/static/"):
                    path=(ROOT/u.path.lstrip("/")).resolve()
                    if path.is_file() and path.is_relative_to(ROOT/"static"):
                        return r.fulfill(path=path)
                return r.abort()
            page.route("**/*",route)
            page.goto("http://esi.test/reporting")
            header=page.locator("#reporting-header")
            assert header.locator("#esi-shell").count()==1
            assert header.evaluate("e=>getComputedStyle(e).backgroundColor")=="rgb(23, 46, 67)"
            assert header.locator(".r-account strong").evaluate("e=>getComputedStyle(e).color")=="rgb(255, 255, 255)"
            assert header.locator(".r-logo img").evaluate("e=>[e.getBoundingClientRect().width,e.getBoundingClientRect().height]")==[60,35]
            assert page.locator(".report-card:not(.future)").count()==7
            assert page.locator(".report-card.future").count()==3
            assert page.locator(".report-grid").first.evaluate("e=>getComputedStyle(e).gridTemplateColumns.split(' ').length")==columns
            assert page.locator(".report-card").first.evaluate("e=>getComputedStyle(e).borderLeftColor")=="rgb(23, 46, 67)"
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
            print(f"Reporting accueil · {width}px · {columns} colonnes · conforme")
            page.close()
        browser.close()


if __name__=="__main__":run()
