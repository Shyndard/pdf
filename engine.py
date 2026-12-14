"""Moteur PDF : un document par processus de traitement."""
import math
import pymupdf as pdf
MAX_PDF = 50 * 1024 * 1024
MAX_PAGES = 300
STATE = {'data': None, 'name': 'document.pdf', 'undo': [], 'redo': [], 'rev': 0}

def document():
    if STATE['data'] is None:
        raise ValueError('Ouvrez d’abord un PDF.')
    return pdf.open(stream=STATE['data'], filetype='pdf')


def save(doc):
    result = doc.tobytes(garbage=4, deflate=True)
    if len(result) > MAX_PDF or len(doc) > MAX_PAGES:
        raise ValueError('Limite de taille ou de pages dépassée.')
    STATE['undo'].append(STATE['data'])
    STATE['redo'].clear()
    STATE['data'] = result
    STATE['rev'] += 1


def info():
    with document() as doc:
        return {'name': STATE['name'], 'pages': len(doc), 'undo': bool(STATE['undo']), 'redo': bool(STATE['redo']), 'rev': STATE['rev']}


def number(v, low, high):
    if isinstance(v, bool) or not isinstance(v, (int, float, str)):
        raise ValueError('Valeur numérique invalide.')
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
                    if len(out) >= 5000 or len(s['text']) > 2000:
                        raise ValueError('Page trop complexe pour l’édition de texte.')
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
            if len(doc) >= MAX_PAGES:
                raise ValueError('Nombre maximal de pages atteint.')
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


