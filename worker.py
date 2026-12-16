"""Processus jetable : entrée JSON + PDF, sortie JSON + octets. Pas de pickle."""
import json
import math
import resource
import sys

MIB = 1024 * 1024
resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
resource.setrlimit(resource.RLIMIT_CPU, (15, 16))
if sys.platform == 'linux':
    resource.setrlimit(resource.RLIMIT_AS, (768*MIB, 768*MIB))
resource.setrlimit(resource.RLIMIT_FSIZE, (64*MIB, 64*MIB))
resource.setrlimit(resource.RLIMIT_NOFILE, (64, 64))
from sandbox import restrict_worker
import engine as e
import pymupdf as pdf


def validate(doc):
    if not doc.is_pdf or doc.needs_pass or not 1 <= len(doc) <= e.MAX_PAGES:
        raise ValueError('PDF invalide, chiffré ou nombre de pages hors limites.')
    for page in doc:
        w, h = page.rect.width, page.rect.height
        if not (math.isfinite(w) and math.isfinite(h) and 1 <= w <= 14400 and 1 <= h <= 14400):
            raise ValueError('Dimensions de page hors limites.')


def process(req, raw):
    op = req['op']
    e.STATE.update(data=raw, rev=0, undo=[], redo=[])
    if op == 'open':
        if not raw.startswith(b'%PDF-'):
            raise ValueError('Signature PDF invalide.')
        with e.document() as doc:
            validate(doc)
            return {'pages':len(doc)}, b''
    if op == 'edit':
        body = req['body']; body['rev'] = 0
        result = e.edit(body)
        return {'pages':result['pages']}, e.STATE['data']
    with e.document() as doc:
        p = e.get_page(doc, req['page'])
        if op == 'page':
            scale = min(e.number(req['scale'], .5, 3), math.sqrt(7_900_000/(p.rect.width*p.rect.height)))
            pix = p.get_pixmap(matrix=pdf.Matrix(scale,scale), alpha=False)
            if pix.width*pix.height > 8_100_000: raise ValueError('Page trop grande.')
            return {}, pix.tobytes('png')
        if op == 'spans':
            data = []
            for i,s in enumerate(e.spans(p)):
                r = pdf.Rect(s['bbox']) * p.rotation_matrix
                box = [r.x0/p.rect.width,r.y0/p.rect.height,r.x1/p.rect.width,r.y1/p.rect.height]
                if not all(math.isfinite(v) and abs(v)<100 for v in box):
                    raise ValueError('Coordonnées de texte invalides.')
                data.append({'id':i,'text':s['text'],'style':e.span_style(s),'box':box})
            return {}, json.dumps(data, ensure_ascii=True, allow_nan=False).encode()
    raise ValueError('Action inconnue.')


def main():
    # plain_text() utilise ce codec chargé à la demande depuis le disque.
    'é'.encode('cp1252')
    restrict_worker()
    try:
        req=json.loads(sys.stdin.buffer.readline(1_100_000))
        raw=sys.stdin.buffer.read(e.MAX_PDF+1)
        if len(raw)>e.MAX_PDF: raise ValueError('PDF trop volumineux.')
        meta, payload=process(req,raw)
        if len(payload)>e.MAX_PDF: raise ValueError('Résultat trop volumineux.')
        head={'ok':True, **meta}
    except Exception:
        # Ne jamais renvoyer les diagnostics de MuPDF ou les entrées utilisateur.
        head={'ok':False};payload=b''
    sys.stdout.buffer.write(json.dumps(head,allow_nan=False).encode()+b'\n'+payload)

if __name__=='__main__': main()
