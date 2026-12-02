import importlib.util, os
LOG = os.path.join(os.environ.get('TEMP', '.'), 'probe.txt')
with open(LOG, 'w') as f:
    f.write('neon_pyserverless: %s\n' % bool(importlib.util.find_spec('neon_pyserverless')))
    try:
        import neon_pyserverless as n
        f.write('attrs: %s\n' % [a for a in dir(n) if not a.startswith('_')])
    except Exception as e:
        f.write('import error: %r\n' % e)
