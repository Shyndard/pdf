"""Application WSGI. Un worker HTTP synchrone ; chaque opération PDF est un sous-processus."""
import argparse
from collections import deque
import json
import logging
import os
from pathlib import Path
import re
import secrets
import subprocess
import sys
import tempfile
import time
from urllib.parse import urlsplit, parse_qs

ROOT = Path(__file__).resolve().parent
MIB = 1024 * 1024
MAX_PDF = 50*MIB
MAX_JSON = 128*1024
MAX_SESSIONS = 8
MAX_MEMORY = 192*MIB
MAX_HISTORY = 64*MIB
TTL = 1800
SESSIONS = {}
# Budget global du worker synchrone, indépendant des en-têtes du proxy.
OPEN_TIMES = deque()
MAX_OPENS_PER_MINUTE = 20
TOKEN_RE = re.compile(r'[A-Za-z0-9_-]{43}\Z')
LOG = logging.getLogger(__name__)


def configure(origin):
    p = urlsplit(origin)
    if (p.scheme not in ('http','https') or not p.hostname or p.username or p.password
        or p.path or p.query or p.fragment or not re.fullmatch(r'[a-zA-Z0-9.\-:\[\]]+', p.netloc)):
        raise RuntimeError('PUBLIC_ORIGIN doit être une origine sans chemin, ex. https://pdf.example.org')
    if p.scheme != 'https' and p.hostname not in ('127.0.0.1','localhost','::1'):
        raise RuntimeError('HTTPS requis côté proxy pour une origine publique.')
    return origin, p.netloc


ORIGIN, HOST = configure(os.environ.get('PUBLIC_ORIGIN','http://127.0.0.1:8765'))
STATIC = {path: (ROOT / file).read_bytes() for path,file in [('/','index.html'),('/style.css','style.css'),('/app.js','app.js')]}


class HTTPError(Exception):
    def __init__(self, status, message):
        self.status, self.message = status, message


def fail(status, message):
    raise HTTPError(status,message)


def respond(start, status, data, mime='application/json; charset=utf-8', extra=()):
    if not isinstance(data, bytes):
        data=json.dumps(data,ensure_ascii=True,allow_nan=False).encode()
    headers=[('Content-Type',mime),('Content-Length',str(len(data))),('Cache-Control','no-store, max-age=0'),
             ('X-Content-Type-Options','nosniff'),('X-Frame-Options','DENY'),('Referrer-Policy','no-referrer'),
             ('Content-Security-Policy',"default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' blob:; connect-src 'self'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'; object-src 'none'"),
             ('Permissions-Policy','camera=(), microphone=(), geolocation=(), payment=(), usb=()'),
             ('Cross-Origin-Resource-Policy','same-origin'),('Cross-Origin-Opener-Policy','same-origin')]
    start(status, headers+list(extra))
    return [data]


def expire():
    now=time.monotonic()
    for k,s in list(SESSIONS.items()):
        if now-s['last'] >= TTL: del SESSIONS[k]


def size(s):
    return sum(len(v[0]) for v in [s['current'],*s['undo'],*s['redo']])


def total(exclude=None):
    return sum(size(s) for k,s in SESSIONS.items() if k!=exclude)


def summary(s):
    return {'name':'document.pdf','pages':s['current'][1],'rev':s['rev'],'undo':bool(s['undo']),'redo':bool(s['redo'])}


def read_body(env,limit,kind=None,empty=False):
    if env.get('HTTP_TRANSFER_ENCODING'):
        fail('400 Bad Request','Encodage de transfert non accepté.')
    n=env.get('CONTENT_LENGTH','')
    if not n:
        if empty: n='0'
        else: fail('411 Length Required','Longueur requise.')
    if not re.fullmatch(r'[0-9]{1,10}',n): fail('400 Bad Request','Longueur invalide.')
    n=int(n)
    if n>limit: fail('413 Payload Too Large','Requête trop volumineuse.')
    if empty and n: fail('400 Bad Request','Corps inattendu.')
    if kind and env.get('CONTENT_TYPE','').split(';')[0].strip().lower()!=kind:
        fail('415 Unsupported Media Type','Type de contenu non accepté.')
    raw=env['wsgi.input'].read(n)
    if len(raw)!=n: fail('400 Bad Request','Requête incomplète.')
    return raw


def run_pdf(raw,req):
    command=[sys.executable,'-B',str(ROOT/'worker.py')]
    # Sortie bornée par RLIMIT_FSIZE, fichier temporaire anonyme (tmpfs en Docker).
    try:
        with tempfile.TemporaryFile() as out:
            payload=json.dumps(req,ensure_ascii=True,allow_nan=False).encode()+b'\n'+raw
            p=subprocess.run(command,input=payload,stdout=out,stderr=subprocess.DEVNULL,
                             timeout=22,check=False,cwd=ROOT,env={'PATH':os.defpath,'LANG':'C.UTF-8','HOME':'/tmp','TMPDIR':'/tmp'})
            if p.returncode: fail('422 Unprocessable Entity','Traitement PDF interrompu ou limite de ressources atteinte.')
            out.seek(0); header=out.readline(4096); meta=json.loads(header)
            result=out.read(MAX_PDF+1)
            if not isinstance(meta,dict) or meta.get('ok') is not True or len(result)>MAX_PDF:
                fail('422 Unprocessable Entity','PDF ou modification non valide, hors limites ou non prise en charge.')
            return meta,result
    except subprocess.TimeoutExpired:
        fail('422 Unprocessable Entity','Temps maximal de traitement dépassé.')
    except (OSError,ValueError,TypeError):
        fail('422 Unprocessable Entity','Impossible de traiter ce PDF.')


def page_count(meta):
    n=meta.get('pages')
    if type(n) is not int or not 1<=n<=300: fail('422 Unprocessable Entity','Nombre de pages invalide.')
    return n


def query(env):
    try:
        q=parse_qs(env.get('QUERY_STRING',''),max_num_fields=4)
        if any(len(v)!=1 for v in q.values()) or set(q)-{'i','scale'}: raise ValueError()
        i=int(q.get('i',['0'])[0]); scale=float(q.get('scale',['1.5'])[0])
        if not 0<=i<300 or not .5<=scale<=3: raise ValueError()
        return i,scale
    except (ValueError,OverflowError): fail('400 Bad Request','Paramètres invalides.')


def application(env,start):
    try:
        path=env.get('PATH_INFO',''); method=env.get('REQUEST_METHOD','')
        # Healthcheck sans données, accessible depuis la boucle locale du conteneur.
        if path=='/healthz' and method=='GET':
            expire()
            return respond(start,'200 OK',{'status':'ok'})
        if env.get('HTTP_HOST')!=HOST: fail('403 Forbidden','Hôte non autorisé.')
        if path in STATIC and method=='GET':
            return respond(start,'200 OK',STATIC[path],{'/':'text/html; charset=utf-8','/style.css':'text/css; charset=utf-8','/app.js':'text/javascript; charset=utf-8'}[path])
        if env.get('HTTP_ORIGIN') not in (None,'',ORIGIN) or env.get('HTTP_SEC_FETCH_SITE')=='cross-site':
            fail('403 Forbidden','Origine non autorisée.')
        routes={'/api/open':'POST','/api/close':'POST','/api/edit':'POST','/api/undo':'POST','/api/redo':'POST','/api/info':'GET','/api/download':'GET','/api/page':'GET','/api/spans':'GET'}
        if path not in routes: fail('404 Not Found','Route inconnue.')
        if method!=routes[path]: fail('405 Method Not Allowed','Méthode non autorisée.')
        # Pas de cookies d'authentification : jeton confidentiel envoyé en en-tête par le JS.
        # L'en-tête non simple empêche une requête cross-origin sans prévol CORS (non autorisé).
        token=env.get('HTTP_X_PDF_TOKEN','')
        if token!='new' and not TOKEN_RE.fullmatch(token): fail('401 Unauthorized','Session invalide.')
        expire(); s=SESSIONS.get(token)
        if path=='/api/open':
            if s is None and len(SESSIONS)>=MAX_SESSIONS: fail('503 Service Unavailable','Capacité de sessions atteinte. Réessayez plus tard.')
            now = time.monotonic()
            while OPEN_TIMES and now - OPEN_TIMES[0] >= 60:
                OPEN_TIMES.popleft()
            if len(OPEN_TIMES) >= MAX_OPENS_PER_MINUTE:
                retry = max(1, 60 - int(now - OPEN_TIMES[0]))
                return respond(start, '429 Too Many Requests',
                               {'error': 'Trop de PDF envoyés. Réessayez dans un instant.'},
                               extra=[('Retry-After', str(retry))])
            raw=read_body(env,MAX_PDF,'application/pdf')
            OPEN_TIMES.append(now)
            if total(token)+len(raw)>MAX_MEMORY: fail('503 Service Unavailable','Capacité mémoire atteinte.')
            meta,_=run_pdf(raw,{'op':'open'}); pages=page_count(meta)
            new=secrets.token_urlsafe(32)
            SESSIONS.pop(token,None)
            s={'current':(raw,pages),'undo':[],'redo':[],'rev':0,'last':time.monotonic()};SESSIONS[new]=s
            return respond(start,'200 OK',{**summary(s),'token':new})
        if s is None: fail('401 Unauthorized','Session expirée. Ouvrez à nouveau le PDF.')
        s['last']=time.monotonic()
        if path=='/api/close':
            read_body(env,0,empty=True);del SESSIONS[token];return respond(start,'200 OK',{'closed':True})
        if path=='/api/info': return respond(start,'200 OK',summary(s))
        if path=='/api/download': return respond(start,'200 OK',s['current'][0],'application/pdf', [('Content-Disposition','attachment; filename="document.pdf"')])
        if path in ('/api/page','/api/spans'):
            i,scale=query(env)
            if i>=s['current'][1]:fail('400 Bad Request','Page inexistante.')
            op=path.rsplit('/',1)[1];_,result=run_pdf(s['current'][0],{'op':op,'page':i,'scale':scale})
            return respond(start,'200 OK',result,'image/png' if op=='page' else 'application/json; charset=utf-8')
        if path=='/api/edit':
            try: body=json.loads(read_body(env,MAX_JSON,'application/json'),parse_constant=lambda x: (_ for _ in ()).throw(ValueError()))
            except (ValueError,RecursionError): fail('400 Bad Request','JSON invalide.')
            if not isinstance(body,dict) or type(body.get('rev')) is not int or type(body.get('page')) is not int or not 0<=body['page']<s['current'][1]:fail('400 Bad Request','Modification invalide.')
            if body['rev']!=s['rev']:fail('409 Conflict','Version du document obsolète.')
            meta,result=run_pdf(s['current'][0],{'op':'edit','body':body});pages=page_count(meta)
            if not result.startswith(b'%PDF-'):fail('422 Unprocessable Entity','Résultat PDF invalide.')
            if total(token)+len(result)>MAX_MEMORY:fail('503 Service Unavailable','Capacité mémoire atteinte.')
            undo=[*s['undo'],s['current']][-15:]
            while undo and (sum(len(x[0]) for x in undo)>MAX_HISTORY or total(token)+len(result)+sum(len(x[0]) for x in undo)>MAX_MEMORY):undo.pop(0)
            s.update(current=(result,pages),undo=undo,redo=[],rev=s['rev']+1)
        elif path in ('/api/undo','/api/redo'):
            read_body(env,0,empty=True); key=path.rsplit('/',1)[1]; other='redo' if key=='undo' else 'undo'
            if s[key]:s[other].append(s['current']);s['current']=s[key].pop();s['rev']+=1
        return respond(start,'200 OK',summary(s))
    except HTTPError as exc: return respond(start,exc.status,{'error':exc.message})
    except Exception:
        LOG.error('Erreur interne pendant une requête.')
        return respond(start,'500 Internal Server Error',{'error':'Erreur interne.'})


def app(env,start):
    return application(env,start)


if __name__=='__main__':
    from wsgiref.simple_server import make_server
    parser=argparse.ArgumentParser(description='Serveur de développement local uniquement')
    parser.add_argument('--port',type=int,default=8765);args=parser.parse_args()
    ORIGIN,HOST=configure(f'http://127.0.0.1:{args.port}')
    print(ORIGIN,flush=True)
    with make_server('127.0.0.1',args.port,app) as server: server.serve_forever()
