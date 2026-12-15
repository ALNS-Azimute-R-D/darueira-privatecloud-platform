"""Generic engine: shared CSS (screen + print), page assembly and HTML -> PDF via headless Chrome.

No personal or company-specific text lives here. Content modules (public under docs/training/iam/content,
private under docs/interviews/, ignored by Git) import this engine.

Usage from a content script:
    import sys; sys.path.insert(0, "<repo>/docs/training/iam/engine")
    from render import write_page
    write_page("out.local.html", title, nav_items, body_html, lang="pt-BR", pdf="out.local.pdf")
"""
import os, shutil, subprocess

CSS = r'''
:root{
  /* palette: cool paper, ink navy, cobalt accent, amber for gaps/risks, green for strengths */
  --bg:#f4f6fa; --surface:#ffffff; --ink:#111b33; --muted:#566079; --line:#d8deea;
  --accent:#2447c9; --accent-soft:#e6ecff; --warn:#b45309; --warn-soft:#fff1de; --ok:#16794c; --ok-soft:#e2f5ea; --code-bg:#0f172a; --code-ink:#e2e8f0;
  --fd:'Bricolage Grotesque','Segoe UI',system-ui,sans-serif; --fb:'IBM Plex Sans','Segoe UI',system-ui,sans-serif; --fm:'IBM Plex Mono',ui-monospace,Menlo,monospace;
  /* layout: sticky left nav on desktop, single column with chip nav on phones; every section is one screen of reading */
}
@media (prefers-color-scheme: dark){:root:not([data-theme="light"]){--bg:#0d1324;--surface:#151d33;--ink:#e8ecf7;--muted:#9aa6c4;--line:#27314d;--accent:#8fa8ff;--accent-soft:#1d2a54;--warn:#f5a54a;--warn-soft:#3a2810;--ok:#5fd39b;--ok-soft:#10301f;--code-bg:#070b16;color-scheme:dark}}
:root[data-theme="dark"]{--bg:#0d1324;--surface:#151d33;--ink:#e8ecf7;--muted:#9aa6c4;--line:#27314d;--accent:#8fa8ff;--accent-soft:#1d2a54;--warn:#f5a54a;--warn-soft:#3a2810;--ok:#5fd39b;--ok-soft:#10301f;--code-bg:#070b16;color-scheme:dark}
*{box-sizing:border-box}
html{scroll-behavior:smooth}
body{margin:0;background:var(--bg);color:var(--ink);font:16px/1.6 var(--fb)}
a{color:var(--accent)}
.wrap{display:grid;grid-template-columns:230px minmax(0,1fr);gap:32px;max-width:1180px;margin:0 auto;padding:0 20px}
nav.side{position:sticky;top:0;align-self:start;height:100vh;overflow:auto;padding:28px 0}
nav.side b{display:block;font:700 13px var(--fd);letter-spacing:.04em;text-transform:uppercase;color:var(--muted);margin-bottom:10px}
nav.side a{display:block;padding:5px 10px;margin:1px 0;border-radius:6px;color:var(--ink);text-decoration:none;font-size:14px}
nav.side a:hover,nav.side a:focus-visible{background:var(--accent-soft);outline:none}
nav.side a span{color:var(--muted);font-family:var(--fm);font-size:12px;margin-right:6px}
main{padding:28px 0 80px;min-width:0}
header.top{padding:8px 0 24px;border-bottom:1px solid var(--line);margin-bottom:8px}
h1{font:800 clamp(30px,5vw,46px)/1.08 var(--fd);margin:0 0 10px;letter-spacing:-.02em;text-wrap:balance}
h2{font:700 28px/1.15 var(--fd);margin:0 0 6px;letter-spacing:-.01em;text-wrap:balance}
h3{font:700 18px/1.25 var(--fd);margin:26px 0 8px}
section{padding:40px 0 8px;scroll-margin-top:8px;border-top:1px solid var(--line)}
section:first-of-type{border-top:0}
.kicker{font:600 12px var(--fm);color:var(--accent);letter-spacing:.06em;text-transform:uppercase;margin-bottom:6px}
.lead{font-size:18px;color:var(--muted);max-width:68ch;margin:0 0 14px}
p,li{max-width:76ch}
.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(250px,1fr));gap:14px;margin:14px 0}
.card{background:var(--surface);border:1px solid var(--line);border-radius:10px;padding:14px 16px}
.card h4{margin:0 0 6px;font:700 15px var(--fd)}
.card p,.card ul{margin:0;font-size:14.5px}
.card ul{padding-left:18px}
.card.ok{border-left:4px solid var(--ok)} .card.warn{border-left:4px solid var(--warn)} .card.hl{border-left:4px solid var(--accent)}
.pill{display:inline-block;font:600 12px var(--fm);padding:1px 8px;border-radius:99px;background:var(--accent-soft);color:var(--accent)}
.pill.ok{background:var(--ok-soft);color:var(--ok)} .pill.warn{background:var(--warn-soft);color:var(--warn)}
.tw{overflow-x:auto;margin:14px 0;border:1px solid var(--line);border-radius:10px;background:var(--surface)}
table{border-collapse:collapse;width:100%;font-size:14px;min-width:560px}
th,td{text-align:left;padding:9px 12px;border-bottom:1px solid var(--line);vertical-align:top}
th{font:700 12px var(--fm);text-transform:uppercase;letter-spacing:.04em;color:var(--muted);background:var(--bg)}
tr:last-child td{border-bottom:0}
code,.m{font-family:var(--fm);font-size:.9em}
td code,li code,p code,.card code{overflow-wrap:anywhere;background:var(--accent-soft);padding:1px 5px;border-radius:4px}
pre.code{background:var(--code-bg);color:var(--code-ink);padding:14px 16px;border-radius:10px;overflow-x:auto;font:13px/1.55 var(--fm);margin:12px 0}
pre.code code{background:none;padding:0;font-size:inherit}
pre.code::before{content:attr(data-lang);display:block;font-size:11px;color:#8b98b8;margin-bottom:6px;text-transform:uppercase;letter-spacing:.06em}
figure.fig{margin:16px 0;background:var(--surface);border:1px solid var(--line);border-radius:10px;padding:12px}
.figscroll{overflow-x:auto}
.svg{display:block;width:100%;min-width:640px;height:auto;color:var(--ink)}
figcaption{font-size:13.5px;color:var(--muted);margin-top:8px;max-width:80ch}
.life{stroke:var(--line);stroke-width:1.5;stroke-dasharray:3 4}
.pbox{fill:var(--accent-soft);stroke:var(--accent);stroke-width:1.2}
.ptxt{fill:var(--ink);font:600 12.5px var(--fb)}
.arr{stroke:currentColor;stroke-width:1.5}
.lbl{fill:var(--ink);font:12px var(--fb);paint-order:stroke;stroke:var(--surface);stroke-width:4px;stroke-linejoin:round}
.note{fill:var(--warn-soft);stroke:var(--warn);stroke-width:1}
.ntxt{fill:var(--ink);font:12px var(--fb)}
.bx{fill:var(--surface);stroke:var(--muted);stroke-width:1.2}
.bx.hl{fill:var(--accent-soft);stroke:var(--accent)} .bx.ok{fill:var(--ok-soft);stroke:var(--ok)} .bx.warn{fill:var(--warn-soft);stroke:var(--warn)} .bx.src{fill:var(--bg);stroke:var(--muted);stroke-dasharray:4 3}
.btxt{fill:var(--ink);font:12px var(--fb)} .btxt.b{font-weight:700;font-size:13px}
.cap{fill:var(--muted);font:12px var(--fb)}
.qa{background:var(--surface);border:1px solid var(--line);border-radius:10px;margin:10px 0;padding:0}
.qa summary{cursor:pointer;padding:12px 16px;font-weight:600;list-style:none}
.qa summary::-webkit-details-marker{display:none}
.qa summary::before{content:"+";display:inline-block;width:18px;color:var(--accent);font-family:var(--fm)}
.qa[open] summary::before{content:"−"}
.qa summary:focus-visible{outline:2px solid var(--accent);border-radius:10px}
.qa .ans{padding:0 16px 14px 34px;font-size:15px}
.qa .ans p{margin:6px 0}
.check{list-style:none;padding:0;margin:8px 0}
.check li{padding:4px 0 4px 26px;position:relative}
.check li::before{content:"";position:absolute;left:0;top:9px;width:14px;height:14px;border:2px solid var(--accent);border-radius:4px}
.callout{background:var(--warn-soft);border-left:4px solid var(--warn);padding:10px 14px;border-radius:0 8px 8px 0;margin:14px 0;font-size:15px;max-width:80ch}
.callout.ok{background:var(--ok-soft);border-color:var(--ok)}
.chips{display:none}
footer{margin-top:40px;color:var(--muted);font-size:13px}
@media (max-width:900px){
  .wrap{grid-template-columns:minmax(0,1fr)}
  nav.side{display:none}
  .chips{display:flex;gap:6px;overflow-x:auto;position:sticky;top:0;background:var(--bg);padding:10px 0;z-index:5;border-bottom:1px solid var(--line)}
  .chips a{white-space:nowrap;padding:4px 12px;border:1px solid var(--line);border-radius:99px;font-size:13px;text-decoration:none;color:var(--ink);background:var(--surface)}
}
@media (prefers-reduced-motion:reduce){html{scroll-behavior:auto}}
''' + r'''
@page{size:A4;margin:12mm}
@media print{
  :root{--bg:#fff}
  html,body{background:#fff;font-size:11pt}
  *{-webkit-print-color-adjust:exact;print-color-adjust:exact}
  nav.side,.chips{display:none!important}
  .wrap{display:block;max-width:none;padding:0}
  main{padding:0}
  section{padding-top:14px;break-before:auto}
  h2,h3{break-after:avoid}
  figure.fig,.card,.tw,pre.code,.qa,.callout,table tr{break-inside:avoid}
  .svg{min-width:0;width:100%}
  .figscroll,.tw{overflow:visible}
  table{min-width:0}
  pre.code{white-space:pre-wrap;overflow:visible;word-break:break-word}
  a{color:inherit;text-decoration:none}
}
'''

FONTS = ('<link rel="preconnect" href="https://fonts.googleapis.com"><link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>'
         '<link href="https://fonts.googleapis.com/css2?family=Bricolage+Grotesque:wght@600;700;800&family=IBM+Plex+Sans:wght@400;600&family=IBM+Plex+Mono:wght@400;600&display=swap" rel="stylesheet">')

def page(title, nav_items, body, lang="pt-BR", header="", print_mode=False, description=""):
    """nav_items: list of (anchor_id, label). print_mode opens every <details> so answers appear in the PDF."""
    nav = "".join('<a href="#%s"><span>%02d</span>%s</a>' % (i, n, t) for n, (i, t) in enumerate(nav_items))
    chips = "".join('<a href="#%s">%s</a>' % (i, t) for i, t in nav_items)
    if print_mode:
        body = body.replace('<details class="qa">', '<details class="qa" open>')
    side = ('<nav class="side" aria-label="Sections">%s</nav>' % nav) if nav_items else ""
    chip = ('<div class="chips">%s</div>' % chips) if nav_items else ""
    meta = '<meta name="claude:search" content="%s">' % description if description else ""
    return ('<!DOCTYPE html>\n<html lang="%s"><head><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width, initial-scale=1"><title>%s</title>%s%s<style>%s</style></head>'
            '<body><div class="wrap">%s<main>%s%s%s</main></div></body></html>') % (lang, title, meta, FONTS, CSS, side, chip, header, body)

def find_chrome():
    for c in ("google-chrome", "chromium", "chromium-browser"):
        p = shutil.which(c)
        if p: return p
    raise RuntimeError("Chrome/Chromium not found in PATH")

def html_to_pdf(html_path, pdf_path):
    html_path = os.path.abspath(html_path); pdf_path = os.path.abspath(pdf_path)
    subprocess.run([find_chrome(), "--headless=new", "--no-sandbox", "--disable-gpu", "--no-pdf-header-footer",
                    "--virtual-time-budget=4000", "--print-to-pdf=" + pdf_path, "file://" + html_path],
                   check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

def write_page(html_out, title, nav_items, body, lang="pt-BR", header="", pdf=None, description=""):
    """Writes the screen HTML; with pdf=<path> also writes a print-mode copy (details open) and converts it."""
    with open(html_out, "w", encoding="utf-8") as f:
        f.write(page(title, nav_items, body, lang, header, False, description))
    if pdf:
        tmp = html_out.replace(".html", ".print.html")
        with open(tmp, "w", encoding="utf-8") as f:
            f.write(page(title, nav_items, body, lang, header, True, description))
        try:
            html_to_pdf(tmp, pdf)
        finally:
            os.remove(tmp)
