import os
if not os.environ.get('PUBLIC_ORIGIN','').startswith('https://'):
    raise RuntimeError('Définir PUBLIC_ORIGIN=https://votre-domaine avant le démarrage en production.')
bind = '0.0.0.0:8080'
workers = 1
worker_class = 'sync'
threads = 1
timeout = 45
graceful_timeout = 30
backlog = 32
worker_tmp_dir = '/tmp'
forwarded_allow_ips = ''
secure_scheme_headers = {}
limit_request_line = 2048
limit_request_fields = 40
limit_request_field_size = 4096
accesslog = None
errorlog = '-'
loglevel = 'warning'
