import os
from urllib.parse import urlparse, parse_qs


def _parse_db_url(url):
    if not url:
        return {}
    p = urlparse(url)
    qs = parse_qs(p.query)
    return {
        'HOST': p.hostname,
        'PORT': p.port or 5432,
        'NAME': p.path.lstrip('/'),
        'USER': p.username,
        'PASSWORD': p.password,
        'SSL': 'sslmode=require' in (url or ''),
        'CHANNEL_BINDING': qs.get('channel_binding', [None])[0],
    }


class Config:
    SECRET_KEY = os.environ.get('SECRET_KEY', 'change-me-in-production')
    MAX_CONTENT_LENGTH = 16 * 1024 * 1024  # 16 MB upload limit

    # Render terminates TLS at its load balancer and sends plain HTTP to
    # gunicorn with X-Forwarded-Proto: https.  ProxyFix (applied in
    # create_app) makes Flask trust that header so request.scheme == 'https'.
    #
    # SESSION_COOKIE_SECURE must be set explicitly here.  Flask's
    # "auto-secure" behaviour checks request.is_secure at the moment it
    # writes the Set-Cookie header, but that happens *after* the response is
    # built and the internal socket is still plain HTTP — so the flag never
    # gets set, the browser discards the cookie on the next HTTPS request,
    # the session is always empty, and / → /auth/login loops forever.
    #
    # On Render: set the env var RENDER=true (Render sets it automatically).
    # Locally the var is absent so the cookie stays plain (no Secure flag),
    # which is correct for http://127.0.0.1.
    _ON_RENDER = bool(os.environ.get('RENDER'))
    SESSION_COOKIE_SECURE = _ON_RENDER
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = 'Lax'

    _FALLBACK_URL = (
        'postgresql://neondb_owner:npg_1ZpM8vgwKBdj@ep-divine-math-bd5clajj-pooler'
        '.c-8.us-east-2.aws.neon.tech/Library_mgt_System'
        '?sslmode=require&channel_binding=require'
    )
    DB_URL = os.environ.get('DATABASE_URL', _FALLBACK_URL)
    DB = _parse_db_url(DB_URL)
