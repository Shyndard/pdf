import io
import subprocess
import sys
import json
import time
import unittest
import pymupdf as pdf
import app


class API(unittest.TestCase):
    def setUp(self):
        app.SESSIONS.clear()
        app.OPEN_TIMES.clear()

    def test_upload_budget(self):
        app.OPEN_TIMES.extend([time.monotonic()] * app.MAX_OPENS_PER_MINUTE)
        status, headers, _ = self.request('/api/open', 'POST', extra={
            'HTTP_X_FORWARDED_FOR': '192.0.2.1', 'wsgi.input': None})
        self.assertEqual(status, 429)
        self.assertIn('Retry-After', headers)
        self.assertEqual(self.request('/healthz')[0], 200)
        app.OPEN_TIMES[0] -= 61
        self.upload('Après expiration')

    def request(self,path,method='GET',token='new',body=b'',mime='',host=None,origin=None,extra=None):
        path,_,query=path.partition('?')
        env={'PATH_INFO':path,'QUERY_STRING':query,'REQUEST_METHOD':method,'HTTP_HOST':host or app.HOST,'HTTP_X_PDF_TOKEN':token,'CONTENT_LENGTH':str(len(body)),'CONTENT_TYPE':mime,'wsgi.input':io.BytesIO(body)}
        if origin is not None:env['HTTP_ORIGIN']=origin
        env.update(extra or {});out=[]
        result=b''.join(app.app(env,lambda status,headers:out.extend([int(status.split()[0]),dict(headers)])))
        return *out,result
    def make_pdf(self,text):
        with pdf.open() as d:
            d.new_page().insert_text((80,100),text)
            return d.tobytes()
    def upload(self,text,token='new'):
        status,headers,body=self.request('/api/open','POST',token,self.make_pdf(text),'application/pdf',origin=app.ORIGIN)
        self.assertEqual(status,200,body);return json.loads(body)['token']
    def edit(self,token,body):return self.request('/api/edit','POST',token,json.dumps(body).encode(),'application/json')
    @unittest.skipUnless(sys.platform == 'linux', 'seccomp Linux')
    def test_sandbox(self):
        result = subprocess.run([sys.executable, '-c', """
import os, socket
from sandbox import restrict_worker
restrict_worker()
for attempt in (socket.socket, lambda: open('/etc/passwd'), lambda: os.execv('/bin/true', ['true'])):
    try:
        attempt()
    except PermissionError:
        continue
    raise AssertionError('Accès inattendu')
print('confined')
"""], check=True, stdout=subprocess.PIPE)
        self.assertEqual(result.stdout, b'confined\n')

    def test_isolation_and_export(self):
        a=self.upload('First secret');b=self.upload('Second secret');self.assertNotEqual(a,b)
        for token,text in [(a,'First secret'),(b,'Second secret')]:
            status,h,data=self.request('/api/download',token=token);self.assertEqual(status,200);self.assertIn('attachment',h['Content-Disposition']);self.assertEqual(h['Cache-Control'],'no-store, max-age=0')
            with pdf.open(stream=data,filetype='pdf') as d:self.assertEqual(d[0].get_text().strip(),text)
        self.assertEqual(self.request('/api/download')[0],401)
        self.assertEqual(self.request('/api/download',token='A'*43)[0],401)
    def test_edit_delete_undo_redo_render(self):
        a=self.upload('Edit me');status,_,body=self.request('/api/spans?i=0',token=a);self.assertEqual(status,200);self.assertEqual(json.loads(body)[0]['text'],'Edit me')
        status,_,body=self.edit(a,{'page':0,'rev':0,'span':0,'action':'replace','text':'New text','style':{'size':24,'bold':True,'color':'#a02030'}});self.assertEqual(status,200,body)
        self.assertEqual(self.edit(a,{'page':0,'rev':0,'span':0,'action':'delete_text'})[0],409)
        status,_,data=self.request('/api/page?i=0&scale=1.5',token=a);self.assertEqual(status,200);self.assertTrue(data.startswith(b'\x89PNG'))
        for route in ('undo','redo'):
            self.assertEqual(self.request('/api/'+route,'POST',a)[0],200)
        self.assertEqual(self.edit(a,{'page':0,'rev':3,'span':0,'action':'delete_text'})[0],200)
        with pdf.open(stream=self.request('/api/download',token=a)[2],filetype='pdf') as d:self.assertEqual(d[0].get_text().strip(),'')
    def test_external_link(self):
        headers={'HTTP_SEC_FETCH_SITE':'cross-site','HTTP_SEC_FETCH_MODE':'navigate','HTTP_SEC_FETCH_DEST':'document','HTTP_X_PDF_TOKEN':''}
        for origin in (None,'null','https://example.org'):
            status,h,body=self.request('/',origin=origin,extra=headers)
            self.assertEqual(status,200)
            self.assertIn('text/html',h['Content-Type'])
            self.assertEqual(body,app.STATIC['/'])
        self.assertEqual(self.request('/api/download',extra=headers)[0],403)

    def test_origin_headers_and_methods(self):
        self.assertEqual(self.request('/',host='attacker.invalid')[0],403)
        self.assertEqual(self.request('/api/open','POST',origin='https://evil.invalid')[0],403)
        self.assertEqual(self.request('/api/open','OPTIONS')[0],405)
        self.assertEqual(self.request('/api/open','POST',extra={'HTTP_SEC_FETCH_SITE':'cross-site'})[0],403)
        self.assertEqual(self.request('/api/open','POST',extra={'HTTP_X_PDF_TOKEN':''})[0],401)
        _,h,_=self.request('/');self.assertIn("script-src 'self'",h['Content-Security-Policy']);self.assertNotIn('Access-Control-Allow-Origin',h)
    def test_limits_and_invalid_input(self):
        self.assertEqual(self.request('/api/open','POST',body=b'bad',mime='application/pdf')[0],422)
        self.assertEqual(self.request('/api/open','POST',mime='text/plain')[0],415)
        self.assertEqual(self.request('/api/open','POST',mime='application/pdf',extra={'CONTENT_LENGTH':str(app.MAX_PDF+1)})[0],413)
        self.assertEqual(self.request('/api/open','POST',mime='application/pdf',extra={'HTTP_TRANSFER_ENCODING':'chunked'})[0],400)
        a=self.upload('Keep me');self.assertEqual(self.edit(a,{'page':0,'rev':0,'action':'bad'})[0],422)
        self.assertEqual(self.request('/api/page?i=-1',token=a)[0],400)
        self.assertEqual(self.request('/api/page?scale=nan',token=a)[0],400)
        self.assertEqual(self.request('/api/edit','POST',a,b'NaN','application/json')[0],400)
    def test_close_expiration_and_rotation(self):
        a=self.upload('Old');b=self.upload('New',a);self.assertEqual(self.request('/api/info',token=a)[0],401)
        app.SESSIONS[b]['last']=time.monotonic()-app.TTL-1
        self.request('/healthz');self.assertNotIn(b,app.SESSIONS)
        c=self.upload('Close');self.assertEqual(self.request('/api/close','POST',c)[0],200);self.assertEqual(self.request('/api/info',token=c)[0],401)
    def test_session_quota(self):
        old=app.MAX_SESSIONS;app.MAX_SESSIONS=1
        try:
            self.upload('One');self.assertEqual(self.request('/api/open','POST',body=self.make_pdf('Two'),mime='application/pdf')[0],503)
        finally:app.MAX_SESSIONS=old

if __name__=='__main__':unittest.main()
