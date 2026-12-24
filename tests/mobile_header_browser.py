"""Visual cascade regression on real Jinja templates, using fictitious operator data."""
from pathlib import Path
from urllib.parse import urlparse
from jinja2 import Environment, FileSystemLoader, select_autoescape

ROOT = Path(__file__).resolve().parents[1]
PAGES = ("qualite_terrain", "operateur_accueil", "operateur_identification", "packing_operator")
ENV = Environment(loader=FileSystemLoader(ROOT / "templates"), autoescape=select_autoescape())
ENV.globals["url_for"] = lambda name, **kwargs: "/static/" + kwargs.get("filename", "")
CTX = dict(user={"id": "test", "profil": "OPERATEUR"}, operator="Agent Test",
           csrf="fixture", nonce="fake", initial_dossier="123456", initial_reference="C-123456-01",
           categories=["CAISSE", "DOCUMENTS", "MATERIEL", "CAMION", "SECURITE", "OEUVRE", "AUTRE"],
           activities=["Transport"], title="Identification opérateur", account_id="test-account",
           g={"esi_user": {"id": "test", "profil": "OPERATEUR"}}, can_return=False, actions={})


def render(name):
    html = ENV.get_template(name + ".html").render(**CTX)
    # The application adds its common styles after the page-specific styles.
    extra = '<link rel="stylesheet" href="/static/esi-block-outline.css"><link rel="stylesheet" href="/static/esi-visual-theme.css">'
    if name == "packing_operator":
        html = html.replace("<html ", '<html data-esi-ui="scan" ', 1)
        extra += '<link rel="stylesheet" href="/static/esi-workspace.css">'
    return html.replace("</head>", extra + "</head>")


def run():
    from playwright.sync_api import sync_playwright
    rendered = {name: render(name) for name in PAGES}
    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True)
        for width in (320, 390, 600):
            page = browser.new_page(viewport={"width": width, "height": 850})
            def route(request):
                url = urlparse(request.request.url)
                if url.hostname != "esi.test":
                    return request.abort()
                if url.path.startswith("/static/"):
                    path = ROOT / url.path.lstrip("/")
                    if path.is_file() and path.resolve().is_relative_to(ROOT / "static"):
                        # Test rendering only, disable scripts to avoid incidental network/camera.
                        return request.abort() if path.suffix == ".js" else request.fulfill(path=path)
                name = url.path.strip("/")
                if name in rendered:
                    return request.fulfill(content_type="text/html; charset=utf-8", body=rendered[name])
                return request.abort()
            page.route("**/*", route)
            for name in PAGES:
                page.goto("http://esi.test/" + name)
                header = page.locator("#esiTerrainHeader .g-header")
                actual = header.evaluate("""e=>{const css=getComputedStyle(e),img=e.querySelector('img'),
                  n=e.querySelector('.g-account strong'),btn=e.querySelector('.g-nav :is(a,button)'),r=e.getBoundingClientRect();
                  return {bg:css.backgroundColor,radius:css.borderRadius,padding:css.padding,gap:css.gap,
                  logo:[img.getBoundingClientRect().width,img.getBoundingClientRect().height],
                  text:getComputedStyle(n).color,button:getComputedStyle(btn).color,width:r.width,
                  visible:img.complete&&img.naturalWidth>0,overflow:e.scrollWidth>e.clientWidth};}""")
                assert actual == {"bg": "rgb(23, 46, 67)", "radius": "0px", "padding": "10px 24px",
                                  "gap": "12px", "logo": [60, 35], "text": "rgb(255, 255, 255)",
                                  "button": "rgb(255, 255, 255)", "width": width,
                                  "visible": True, "overflow": False}, (name, width, actual)
                assert page.locator("main > #esiTerrainHeader").count() == 0
                assert header.evaluate("""e=>{const b=e.querySelector('.g-brand').getBoundingClientRect(),
                    a=e.querySelector('.g-account').getBoundingClientRect();
                    return a.top>=b.bottom||a.left>=b.right;}"""), (name,width,"brand/account overlap")
                print(f"{name} · {width}px · bandeau conforme")
            page.close()
        browser.close()


if __name__ == "__main__":
    run()
