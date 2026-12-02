"""Probe each Neon IP on 5432 with SNI, and try Postgres startup."""
import os
import socket
import ssl

HOST = 'ep-divine-math-bd5clajj-pooler.c-8.us-east-2.aws.neon.tech'
IPS = ['3.14.138.241', '3.142.41.151', '77.112.129.102']
LOG = os.path.join(os.environ.get('TEMP', '.'), 'probe.txt')


def postgres_probe(ip, port):
    try:
        ctx = ssl.create_default_context()
        raw = socket.create_connection((ip, port), timeout=15)
        s = ctx.wrap_socket(raw, server_hostname=HOST)
        cert = s.getpeercert().get('subject')
        # Send the Postgres SSLRequest message.
        s.sendall(b'\x00\x00\x00\x08\x04\xd2\x16\x2f')
        resp = s.recv(1)
        return f'TLS ok ({cert}); SSLRequest reply={resp!r}'
    except Exception as e:
        return f'FAILED {type(e).__name__}: {e}'


with open(LOG, 'w') as f:
    for ip in IPS:
        r = postgres_probe(ip, 5432)
        f.write(f'{ip}:5432 -> {r}\n')
    # also 443 on AWS IPs for completeness
    for ip in IPS:
        try:
            ctx = ssl.create_default_context()
            raw = socket.create_connection((ip, 443), timeout=15)
            s = ctx.wrap_socket(raw, server_hostname=HOST)
            f.write(f'{ip}:443 -> TLS ok\n')
            s.close()
        except Exception as e:
            f.write(f'{ip}:443 -> FAILED {type(e).__name__}: {e}\n')
print('done')
