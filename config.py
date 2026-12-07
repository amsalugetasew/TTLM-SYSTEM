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

    # SESSION_COOKIE_SECURE=True is safe unconditionally:
    #   • On Render (HTTPS behind a load balancer) it ensures the browser only
    #     sends the session cookie over HTTPS, which is what we want.
    #   • Locally (http://127.0.0.1 or http://localhost) all major browsers
    #     (Chrome, Firefox, Safari) explicitly exempt 127.0.0.1 and localhost
    #     from the Secure-cookie restriction, so the cookie is still sent and
    #     local dev works normally.
    # Do NOT gate this on a RENDER env var — Render does not inject that var
    # automatically, so the gate silently leaves Secure=False in production,
    # which causes the browser to drop the session cookie on HTTPS and
    # produces the / → /auth/login → /lms/dashboard → /auth/login infinite
    # redirect loop.
    SESSION_COOKIE_SECURE = True
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = 'Lax'

    _FALLBACK_URL = (
        'postgresql://neondb_owner:npg_1ZpM8vgwKBdj@ep-divine-math-bd5clajj-pooler'
        '.c-8.us-east-2.aws.neon.tech/Library_mgt_System'
        '?sslmode=require&channel_binding=require'
    )
    DB_URL = os.environ.get('DATABASE_URL', _FALLBACK_URL)
    DB = _parse_db_url(DB_URL)
