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

    # DATABASE_URL must be set as an environment variable on the server.
    # For local development where port 5432 is blocked, set DATABASE_URL to
    # use port 443 in the environment instead of hardcoding it here.
    DB_URL = os.environ.get('DATABASE_URL', '')
    DB = _parse_db_url(DB_URL)
