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
    # Set SECRET_KEY in the environment for stable sessions across restarts.
    SECRET_KEY = os.environ.get('SECRET_KEY', 'change-me-in-production')
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    MAX_CONTENT_LENGTH = 16 * 1024 * 1024  # 16 MB upload limit

    # Render (and most PaaS) terminate TLS at their load balancer and forward
    # requests to the app over plain HTTP.  Without these settings Flask marks
    # the session cookie Secure=False (fine locally) but also fails to trust
    # the X-Forwarded-Proto header, so url_for() generates http:// URLs.
    # SESSION_COOKIE_SECURE=True makes the browser only send the cookie over
    # HTTPS; PREFERRED_URL_SCHEME tells url_for() to build https:// links.
    # Both are gated on a RENDER env var so local dev is unaffected.
    _ON_RENDER = os.environ.get('RENDER', '')  # Render sets this automatically
    SESSION_COOKIE_SECURE = bool(_ON_RENDER)
    SESSION_COOKIE_SAMESITE = 'Lax'
    SESSION_COOKIE_HTTPONLY = True
    PREFERRED_URL_SCHEME = 'https' if _ON_RENDER else 'http'

    # DATABASE_URL should be set as an environment variable on the server.
    # The fallback below is used when the env var is not set (e.g. first deploy).
    _FALLBACK_URL = (
        'postgresql://neondb_owner:npg_1ZpM8vgwKBdj@ep-divine-math-bd5clajj-pooler'
        '.c-8.us-east-2.aws.neon.tech/Library_mgt_System'
        '?sslmode=require&channel_binding=require'
    )
    DB_URL = os.environ.get('DATABASE_URL', _FALLBACK_URL)
    DB = _parse_db_url(DB_URL)
