import os
import secrets

BASE_DIR = os.path.abspath(os.path.dirname(__file__))

class Config:
    SECRET_KEY = os.environ.get('SECRET_KEY') or secrets.token_hex(32)
    DATABASE_PATH = os.path.join(BASE_DIR, 'instance', 'cms.db')
    BACKUP_DIR = os.path.join(BASE_DIR, 'backups')
    DEFAULT_LANGUAGE = 'en'
    # LMS defaults
    LMS_LOAN_PERIOD_DAYS = 14
    LMS_MAX_ACTIVE_LOANS = 3
    LMS_DUE_SOON_DAYS = 2
    LMS_BOOK_PREFIX = 'B'
    LMS_MEMBER_PREFIX = 'M'
    LMS_LOAN_PREFIX = 'L'
