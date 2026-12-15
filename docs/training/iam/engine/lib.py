import html
def esc(s): return html.escape(s, quote=False)

DEFS = '<defs><marker id="%s" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse"><path d="M0,0 L10,5 L0,10 z" fill="currentColor"/></marker></defs>'

_uid = [0]
def _id():
    _uid[0] += 1
    return "ah%d" % _uid[0]

def fig(svg, caption):
    return '<figure class="fig"><div class="figscroll">%s</div><figcaption>%s</figcaption></figure>' % (svg, caption)

def seq(aria, parts, msgs, col=215, rowh=36):
    mid = _id()
    W = col * len(parts)
    x = lambda i: col * (i + 0.5)
    top = 42
    H = top + rowh * len(msgs) + 22
    o = ['<svg role="img" aria-label="%s" viewBox="0 0 %d %d" class="svg">' % (esc(aria), W, H), DEFS % mid]
    for i, p in enumerate(parts):
        o.append('<line x1="%g" y1="34" x2="%g" y2="%d" class="life"/>' % (x(i), x(i), H - 8))
        o.append('<rect x="%g" y="4" width="%d" height="30" rx="6" class="pbox"/>' % (x(i) - 85, 170))
        o.append('<text x="%g" y="24" text-anchor="middle" class="ptxt">%s</text>' % (x(i), esc(p)))
    n = 0
    for k, m in enumerate(msgs):
        a, b, label = m[0], m[1], m[2]
        kind = m[3] if len(m) > 3 else "solid"
        y = top + rowh * k + rowh / 2 + 6
        if kind == "note":
            xa, xb = x(min(a, b)) - 70, x(max(a, b)) + 70
            o.append('<rect x="%g" y="%g" width="%g" height="22" rx="4" class="note"/>' % (xa, y - 14, xb - xa))
            o.append('<text x="%g" y="%g" text-anchor="middle" class="ntxt">%s</text>' % ((xa + xb) / 2, y + 1, esc(label)))
            continue
        n += 1
        lab = "%d. %s" % (n, label)
        if a == b:
            xa = x(a)
            if a == len(parts) - 1:
                o.append('<path d="M%g,%g h-38 v14 h38" class="arr" fill="none" marker-end="url(#%s)"/>' % (xa, y - 6, mid))
                o.append('<text x="%g" y="%g" class="lbl" text-anchor="end">%s</text>' % (xa - 46, y + 6, esc(lab)))
            else:
                o.append('<path d="M%g,%g h38 v14 h-38" class="arr" fill="none" marker-end="url(#%s)"/>' % (xa, y - 6, mid))
                o.append('<text x="%g" y="%g" class="lbl" text-anchor="start">%s</text>' % (xa + 46, y + 6, esc(lab)))
            continue
        dash = ' stroke-dasharray="5 4"' if kind == "dash" else ""
        d = 1 if b > a else -1
        o.append('<line x1="%g" y1="%g" x2="%g" y2="%g" class="arr"%s marker-end="url(#%s)"/>' % (x(a) + d * 4, y, x(b) - d * 4, y, dash, mid))
        o.append('<text x="%g" y="%g" text-anchor="middle" class="lbl">%s</text>' % ((x(a) + x(b)) / 2, y - 7, esc(lab)))
    o.append('</svg>')
    return "".join(o)

class Flow:
    """free-form boxes and arrows"""
    def __init__(self, w, h, aria):
        self.w, self.h, self.aria = w, h, aria
        self.mid = _id()
        self.o = []
    def box(self, x, y, w, h, lines, cls="bx"):
        if isinstance(lines, str): lines = [lines]
        self.o.append('<rect x="%g" y="%g" width="%g" height="%g" rx="7" class="%s"/>' % (x, y, w, h, cls))
        n = len(lines); lh = 15
        y0 = y + h / 2 - (n - 1) * lh / 2 + 4
        for i, t in enumerate(lines):
            c = "btxt b" if (i == 0 and n > 1) else "btxt"
            self.o.append('<text x="%g" y="%g" text-anchor="middle" class="%s">%s</text>' % (x + w / 2, y0 + i * lh, c, esc(t)))
    def arrow(self, x1, y1, x2, y2, label=None, dash=False, lx=None, ly=None, anchor="middle"):
        ds = ' stroke-dasharray="5 4"' if dash else ""
        self.o.append('<line x1="%g" y1="%g" x2="%g" y2="%g" class="arr"%s marker-end="url(#%s)"/>' % (x1, y1, x2, y2, ds, self.mid))
        if label:
            lx = lx if lx is not None else (x1 + x2) / 2
            ly = ly if ly is not None else (y1 + y2) / 2 - 6
            self.o.append('<text x="%g" y="%g" text-anchor="%s" class="lbl">%s</text>' % (lx, ly, anchor, esc(label)))
    def poly(self, pts, label=None, lx=0, ly=0, dash=False):
        ds = ' stroke-dasharray="5 4"' if dash else ""
        self.o.append('<polyline points="%s" fill="none" class="arr"%s marker-end="url(#%s)"/>' % (" ".join("%g,%g" % p for p in pts), ds, self.mid))
        if label: self.o.append('<text x="%g" y="%g" text-anchor="middle" class="lbl">%s</text>' % (lx, ly, esc(label)))
    def text(self, x, y, t, cls="cap", anchor="middle"):
        self.o.append('<text x="%g" y="%g" text-anchor="%s" class="%s">%s</text>' % (x, y, anchor, cls, esc(t)))
    def render(self):
        return '<svg role="img" aria-label="%s" viewBox="0 0 %d %d" class="svg">%s%s</svg>' % (esc(self.aria), self.w, self.h, DEFS % self.mid, "".join(self.o))

def table(head, rows, cls=""):
    h = "".join("<th>%s</th>" % c for c in head)
    r = "".join("<tr>" + "".join("<td>%s</td>" % c for c in row) + "</tr>" for row in rows)
    return '<div class="tw"><table class="%s"><thead><tr>%s</tr></thead><tbody>%s</tbody></table></div>' % (cls, h, r)

def code(txt, lang=""):
    return '<pre class="code" data-lang="%s"><code>%s</code></pre>' % (lang, esc(txt.strip("\n")))
