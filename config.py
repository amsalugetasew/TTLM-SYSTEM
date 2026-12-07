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

    # On Render, the load balancer terminates TLS and forwards plain HTTP to
    # gunicorn.  ProxyFix makes Flask see request.scheme == 'https', but
    # url_for() still builds http:// links unless PREFERRED_URL_SCHEME is also
    # set.  Without it Flask generates http:// redirects, Render upgrades them
    # back to https://, and the cycle repeats — ERR_TOO_MANY_REDIRECTS.
    # Set PREFERRED_URL_SCHEME=https in the Render environment variables.
    PREFERRED_URL_SCHEME = os.environ.get('PREFERRED_URL_SCHEME', 'http')

    # Session cookie settings — works correctly on both local and Render.
    # We do NOT set SESSION_COOKIE_SECURE=True here because ProxyFix makes
    # Flask aware it's on HTTPS, so Flask sets Secure automatically when the
    # request is HTTPS. Setting it manually to True breaks local dev and can
    # cause the cookie to be dropped if ProxyFix hasn't run yet.
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = 'Lax'

    _FALLBACK_URL = (
        'postgresql://neondb_owner:npg_1ZpM8vgwKBdj@ep-divine-math-bd5clajj-pooler'
        '.c-8.us-east-2.aws.neon.tech/Library_mgt_System'
        '?sslmode=require&channel_binding=require'
    )
    DB_URL = os.environ.get('DATABASE_URL', _FALLBACK_URL)
    DB = _parse_db_url(DB_URL)
