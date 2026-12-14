"""PDF Studio : serveur local, Python 3.10+ et PyMuPDF."""
import argparse
import json
import math
import secrets
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit, parse_qs
import pymupdf as pdf

ROOT = Path(__file__).resolve().parent
MAX_PDF = 50 * 1024 * 1024
TOKEN = secrets.token_urlsafe(32)
LOCK = threading.RLock()
STATE = {'data': None, 'name': 'document.pdf', 'undo': [], 'redo': [], 'rev': 0}


def document():
    if STATE['data'] is None:
        raise ValueError('Ouvrez d’abord un PDF.')
    return pdf.open(stream=STATE['data'], filetype='pdf')


def save(doc):
    result = doc.tobytes(garbage=4, deflate=True)
    STATE['undo'].append(STATE['data'])
    while len(STATE['undo']) > 15 or (len(STATE['undo']) > 1 and sum(map(len, STATE['undo'])) > 150 * 1024 * 1024):
        STATE['undo'].pop(0)
    STATE['redo'].clear()
    STATE['data'] = result
    STATE['rev'] += 1


def info():
    with document() as doc:
        return {'name': STATE['name'], 'pages': len(doc), 'undo': bool(STATE['undo']), 'redo': bool(STATE['redo']), 'rev': STATE['rev']}


def number(v, low, high):
    n = float(v)
    if not math.isfinite(n) or not low <= n <= high:
        raise ValueError('Valeur hors limites.')
    return n


def point(page, xy):
    return pdf.Point(number(xy[0], 0, 1) * page.rect.width, number(xy[1], 0, 1) * page.rect.height) * page.derotation_matrix


def rectangle(page, a, b):
    p, q = point(page, a), point(page, b)
    return pdf.Rect(min(p.x, q.x), min(p.y, q.y), max(p.x, q.x), max(p.y, q.y))


def color(s):
    if not isinstance(s, str) or len(s) != 7 or not s.startswith('#'):
        raise ValueError('Couleur invalide.')
    return tuple(int(s[i:i+2], 16) / 255 for i in (1, 3, 5))


def spans(page):
    out = []
    for block in page.get_text('dict', flags=pdf.TEXTFLAGS_DICT & ~pdf.TEXT_PRESERVE_IMAGES)['blocks']:
        for line in block.get('lines', []):
            if abs(line['dir'][0] - 1) > 0.01 or abs(line['dir'][1]) > 0.01:
                continue
            for s in line['spans']:
                if s['text'].strip():
                    out.append(s)
    return out


FONT_NAMES = {
    'helv': ('helv','hebo','heit','hebi'),
    'tiro': ('tiro','tibo','tiit','tibi'),
    'cour': ('cour','cobo','coit','cobi'),
}


def span_style(s):
    flags = s['flags']
    return {'family': 'cour' if flags & 8 else ('tiro' if flags & 4 else 'helv'),
            'bold': bool(flags & 16), 'italic': bool(flags & 2),
            'size': round(s['size'], 4), 'color': f"#{s['color'] & 0xffffff:06x}",
            'originalFont': s['font'], 'align': 'left', 'spacing': 1.2}


def get_page(doc, i):
    i = int(i)
    if not 0 <= i < len(doc):
        raise ValueError('Page inexistante.')
    return doc[i]


def plain_text(s):
    if not isinstance(s, str) or len(s) > 2000 or not s.strip():
        raise ValueError('Saisissez un texte de 1 à 2 000 caractères.')
    try:
        s.encode('cp1252')
    except UnicodeEncodeError:
        raise ValueError('Cette version accepte le français et les caractères Windows-1252, sans emoji.')
    return s


def edit(body):
    if body.get('rev') != STATE['rev']:
        raise ValueError('Document modifié ailleurs. Actualisez la page.')
    with document() as doc:
        p = get_page(doc, body['page'])
        action = body['action']
        if action == 'rotate':
            p.set_rotation((p.rotation + 90) % 360)
        elif action == 'delete':
            if len(doc) == 1:
                raise ValueError('Impossible de supprimer la dernière page.')
            doc.delete_page(p.number)
        elif action == 'blank':
            doc.new_page(p.number + 1, width=p.rect.width, height=p.rect.height)
        elif action == 'text':
            t = plain_text(body['text'])
            pos = point(p, body['at'])
            size = number(body['size'], 6, 72)
            # Offset the baseline from the clicked top edge in display coordinates.
            display = pos * p.rotation_matrix
            display.y += size
            font = pdf.Font('helv')
            lines = t.splitlines()
            if display.y + (len(lines)-1)*size*1.2 > p.rect.height or display.x + max(font.text_length(x, fontsize=size) for x in lines) > p.rect.width:
                raise ValueError('Le texte dépasse de la page. Réduisez sa taille ou changez sa position.')
            for j, line in enumerate(lines):
                at = pdf.Point(display.x, display.y + j*size*1.2) * p.derotation_matrix
                p.insert_text(at, line, fontsize=size, fontname='helv', color=color(body['color']), rotate=p.rotation)
        elif action in ('replace', 'delete_text'):
            ss = spans(p)
            idx = int(body['span'])
            if not 0 <= idx < len(ss):
                raise ValueError('Texte introuvable.')
            s = ss[idx]
            raw = body.get('text', '') if action == 'replace' else ''
            if not isinstance(raw, str) or len(raw) > 2000:
                raise ValueError('Texte invalide (2 000 caractères maximum).')
            t = plain_text(raw) if raw.strip() else ''
            r = pdf.Rect(s['bbox'])
            if t:
                original = span_style(s)
                style = body.get('style', {})
                if not isinstance(style, dict):
                    raise ValueError('Format de texte invalide.')
                family = style.get('family', original['family'])
                bold = style.get('bold', original['bold'])
                italic = style.get('italic', original['italic'])
                if family not in FONT_NAMES or not isinstance(bold, bool) or not isinstance(italic, bool):
                    raise ValueError('Police invalide.')
                fontname = FONT_NAMES[family][int(bold)+2*int(italic)]
                font = pdf.Font(fontname)
                size = number(style.get('size', original['size']), .5, 300)
                c = color(style.get('color', original['color']))
                align = style.get('align', 'left')
                if align not in ('left', 'center', 'right'):
                    raise ValueError('Alignement invalide.')
                spacing = number(style.get('spacing', 1.2), .8, 3)
                lines = t.replace('\r\n', '\n').replace('\r', '\n').split('\n')
                # The original baseline stays fixed; alignment uses the old span width.
                bounds = p.rect * p.derotation_matrix
                placements = []
                for i, line in enumerate(lines):
                    width = font.text_length(line, fontsize=size)
                    x = r.x0 if align == 'left' else ((r.x0+r.x1-width)/2 if align == 'center' else r.x1-width)
                    y = s['origin'][1] + i * size * spacing
                    if line and (x < bounds.x0-.1 or x+width > bounds.x1+.1 or y-size*font.ascender < bounds.y0-.1 or y-size*font.descender > bounds.y1+.1):
                        raise ValueError('Le texte dépasse de la page. Réduisez sa taille ou modifiez le texte ou l’alignement.')
                    placements.append((x, y, line))
            # Remove glyphs without covering the background, then insert the replacement.
            band = pdf.Rect(r.x0, r.y0 + r.height*.30, r.x1, r.y1-r.height*.30)
            p.add_redact_annot(band, fill=False, cross_out=False)
            p.apply_redactions(images=0, graphics=0, text=0)
            if t:
                for x, y, line in placements:
                    if line:
                        p.insert_text((x,y), line, fontname=fontname, fontsize=size, color=c)
        elif action in ('highlight','whiteout','rect'):
            r = rectangle(p, body['a'], body['b'])
            if r.width < .5 or r.height < .5:
                raise ValueError('Tracez une zone plus grande.')
            c = color(body['color'])
            if action == 'highlight':
                p.draw_rect(r, color=None, fill=c, fill_opacity=.32, overlay=True)
            elif action == 'whiteout':
                p.draw_rect(r, color=None, fill=(1,1,1), overlay=True)
            else:
                p.draw_rect(r, color=c, width=number(body['width'], .5, 20), overlay=True)
        elif action == 'pen':
            pts = body['points']
            if not 2 <= len(pts) <= 5000:
                raise ValueError('Tracez un trait.')
            p.draw_polyline([point(p, v) for v in pts], color=color(body['color']), width=number(body['width'], .5, 20), lineCap=1, lineJoin=1, overlay=True)
        else:
            raise ValueError('Outil inconnu.')
        save(doc)
    return info()


class Handler(BaseHTTPRequestHandler):
    def send(self, data, mime='application/json; charset=utf-8', status=200, extra=None):
        self.send_response(status)
        self.send_header('Content-Type', mime)
        self.send_header('Content-Length', str(len(data)))
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('Referrer-Policy', 'no-referrer')
        self.send_header('X-Frame-Options', 'DENY')
        for k,v in (extra or {}).items(): self.send_header(k,v)
        self.end_headers()
        self.wfile.write(data)

    def j(self, data, status=200):
        self.send(json.dumps(data, ensure_ascii=False).encode(), status=status)

    def trusted(self, auth=True):
        port = self.server.server_port
        allowed = {f'127.0.0.1:{port}', f'localhost:{port}'}
        if self.headers.get('Host') not in allowed:
            return False
        origin = self.headers.get('Origin')
        if origin and origin not in {f'http://{x}' for x in allowed}:
            return False
        return not auth or secrets.compare_digest(self.headers.get('X-PDF-Token', ''), TOKEN)

    def do_GET(self):
        u = urlsplit(self.path)
        if u.path == '/':
            if not self.trusted(False): return self.j({'error':'Accès refusé.'},403)
            html = (ROOT/'index.html').read_text(encoding='utf-8').replace('__TOKEN__',TOKEN)
            return self.send(html.encode(),'text/html; charset=utf-8')
        if not self.trusted(): return self.j({'error':'Accès refusé.'},403)
        try:
            with LOCK:
                if u.path == '/api/info': return self.j(info())
                if u.path == '/api/download':
                    if STATE['data'] is None: raise ValueError('Aucun document.')
                    return self.send(STATE['data'],'application/pdf')
                if u.path == '/api/page':
                    q = parse_qs(u.query)
                    with document() as doc:
                        p = get_page(doc,q.get('i',['0'])[0])
                        scale = min(number(q.get('scale',['1.5'])[0], .5, 3), math.sqrt(16_000_000/max(p.rect.width*p.rect.height,1)))
                        pix = p.get_pixmap(matrix=pdf.Matrix(scale,scale), alpha=False)
                        return self.send(pix.tobytes('png'),'image/png')
                if u.path == '/api/spans':
                    q = parse_qs(u.query)
                    with document() as doc:
                        p = get_page(doc,q.get('i',['0'])[0])
                        data=[]
                        for i,s in enumerate(spans(p)):
                            r = pdf.Rect(s['bbox']) * p.rotation_matrix
                            data.append({'id':i,'text':s['text'],'style':span_style(s),'box':[r.x0/p.rect.width,r.y0/p.rect.height,r.x1/p.rect.width,r.y1/p.rect.height]})
                        return self.j(data)
                return self.j({'error':'Route inconnue.'},404)
        except Exception as e:
            return self.j({'error':str(e)},400)

    def do_POST(self):
        if not self.trusted(): return self.j({'error':'Accès refusé.'},403)
        try:
            n = int(self.headers.get('Content-Length','0'))
            limit = MAX_PDF if self.path == '/api/open' else 1_000_000
            if not 0 <= n <= limit: raise ValueError('Fichier ou requête trop volumineux (PDF : 50 Mo maximum).')
            raw = self.rfile.read(n)
            with LOCK:
                if self.path == '/api/open':
                    with pdf.open(stream=raw,filetype='pdf') as doc:
                        if not doc.is_pdf or doc.needs_pass or len(doc)==0:
                            raise ValueError('PDF invalide, vide ou protégé par mot de passe.')
                    STATE.update(data=raw,name='document.pdf',undo=[],redo=[],rev=STATE['rev']+1)
                    return self.j(info())
                if self.path == '/api/edit': return self.j(edit(json.loads(raw)))
                if self.path in ('/api/undo','/api/redo'):
                    key = self.path.split('/')[-1]; other = 'redo' if key=='undo' else 'undo'
                    if STATE[key]:
                        STATE[other].append(STATE['data']); STATE['data']=STATE[key].pop(); STATE['rev']+=1
                    return self.j(info())
                return self.j({'error':'Route inconnue.'},404)
        except Exception as e:
            return self.j({'error':str(e)},400)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description='PDF Studio local')
    parser.add_argument('--port',type=int,default=8765)
    parser.add_argument('--no-browser',action='store_true')
    args = parser.parse_args()
    server = ThreadingHTTPServer(('127.0.0.1',args.port),Handler)
    url = f'http://127.0.0.1:{server.server_port}'
    print(f'PDF Studio : {url}\nCtrl+C pour arrêter.',flush=True)
    if not args.no_browser: threading.Timer(.3,lambda:webbrowser.open(url)).start()
    try: server.serve_forever()
    except KeyboardInterrupt: pass
    finally: server.server_close()
