"""Probe Neon's HTTPS /sql endpoint (the serverless-driver protocol)."""
import json
import os
import urllib.request

CONN = ('postgresql://neondb_owner:npg_1ZpM8vgwKBdj@ep-divine-math-bd5clajj-pooler'
        '.c-8.us-east-2.aws.neon.tech/Library_mgt_System?sslmode=require')
API = 'https://api.c-8.us-east-2.aws.neon.tech/sql'

LOG = os.path.join(os.environ.get('TEMP', '.'), 'probe.txt')
body = json.dumps({'query': 'SELECT 1 AS one', 'params': []}).encode()
req = urllib.request.Request(API, data=body, method='POST', headers={
    'Content-Type': 'application/json',
    'Neon-Connection-String': CONN,
    'Neon-Array-Mode': 'true',
})
with open(LOG, 'w') as f:
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            data = r.read().decode()
            f.write(f'status {r.status}\n{data}\n')
    except Exception as e:
        f.write(f'FAILED: {type(e).__name__}: {e}\n')
        if hasattr(e, 'read'):
            f.write(e.read().decode()[:2000])
