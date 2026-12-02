import os
from urllib.parse import urlparse


def _parse_db_url(url):
    p = urlparse(url)
    return {
        'HOST': p.hostname,
        'PORT': p.port or 5432,
        'NAME': p.path.lstrip('/'),
        'USER': p.username,
        'PASSWORD': p.password,
        'SSL': 'sslmode=require' in (url or ''),
    }


class Config:
    # Set SECRET_KEY in the environment for stable sessions across restarts.
    SECRET_KEY = os.environ.get('SECRET_KEY', 'change-me-in-production')
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    MAX_CONTENT_LENGTH = 16 * 1024 * 1024  # 16 MB upload limit

    # Port 443 is used because this network blocks the standard Postgres
    # port 5432; Neon's SNI endpoint accepts Postgres over 443.
    DB_URL = os.environ.get(
        'DATABASE_URL',
        'postgresql://neondb_owner:npg_1ZpM8vgwKBdj@ep-divine-math-bd5clajj-pooler.'
        'c-8.us-east-2.aws.neon.tech:443/Library_mgt_System?sslmode=require',
    )
    DB = _parse_db_url(DB_URL)
