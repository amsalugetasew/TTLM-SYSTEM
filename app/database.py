import sqlite3
import os
from flask import g, current_app


def get_db():
    if 'db' not in g:
        db_path = current_app.config['DATABASE_PATH']
        os.makedirs(os.path.dirname(db_path), exist_ok=True)
        g.db = sqlite3.connect(db_path, detect_types=sqlite3.PARSE_DECLTYPES)
        g.db.row_factory = sqlite3.Row
        g.db.execute('PRAGMA foreign_keys = ON')
        g.db.execute('PRAGMA journal_mode = WAL')
    return g.db


def close_db(e=None):
    db = g.pop('db', None)
    if db is not None:
        db.close()


def init_db():
    from flask import current_app
    db_path = current_app.config['DATABASE_PATH']
    os.makedirs(os.path.dirname(db_path), exist_ok=True)
    conn = sqlite3.connect(db_path)
    conn.execute('PRAGMA foreign_keys = ON')
    conn.execute('PRAGMA journal_mode = WAL')

    conn.executescript('''
        CREATE TABLE IF NOT EXISTS users (
            id               INTEGER PRIMARY KEY AUTOINCREMENT,
            username         TEXT    NOT NULL UNIQUE COLLATE NOCASE,
            password_hash    TEXT    NOT NULL,
            display_name     TEXT    NOT NULL,
            role             TEXT    NOT NULL DEFAULT 'librarian',
            is_active        INTEGER NOT NULL DEFAULT 1,
            preferred_lang   TEXT    NOT NULL DEFAULT 'en',
            created_at       TEXT    NOT NULL DEFAULT (datetime('now')),
            updated_at       TEXT    NOT NULL DEFAULT (datetime('now'))
        );
        CREATE TABLE IF NOT EXISTS module_registry (
            module_code         TEXT PRIMARY KEY,
            module_name_en      TEXT NOT NULL,
            module_name_am      TEXT NOT NULL,
            is_enabled          INTEGER NOT NULL DEFAULT 0,
            availability_status TEXT NOT NULL DEFAULT 'coming_soon',
            sort_order          INTEGER NOT NULL DEFAULT 99
        );
        CREATE TABLE IF NOT EXISTS audit_logs (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            module      TEXT    NOT NULL DEFAULT 'CMS',
            actor_id    INTEGER,
            action      TEXT    NOT NULL,
            record_type TEXT,
            record_id   TEXT,
            detail      TEXT,
            timestamp   TEXT    NOT NULL DEFAULT (datetime('now')),
            FOREIGN KEY (actor_id) REFERENCES users(id)
        );
        CREATE TABLE IF NOT EXISTS settings (
            key   TEXT PRIMARY KEY,
            value TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS lms_categories (
            id      INTEGER PRIMARY KEY AUTOINCREMENT,
            name_en TEXT NOT NULL UNIQUE,
            name_am TEXT NOT NULL DEFAULT ''
        );
        CREATE TABLE IF NOT EXISTS lms_shelves (
            id      INTEGER PRIMARY KEY AUTOINCREMENT,
            name_en TEXT NOT NULL UNIQUE,
            name_am TEXT NOT NULL DEFAULT ''
        );
        CREATE TABLE IF NOT EXISTS lms_books (
            id               INTEGER PRIMARY KEY AUTOINCREMENT,
            book_code        TEXT    NOT NULL UNIQUE,
            title_en         TEXT    NOT NULL,
            title_am         TEXT    NOT NULL DEFAULT '',
            author           TEXT    NOT NULL DEFAULT '',
            isbn             TEXT,
            category_id      INTEGER REFERENCES lms_categories(id),
            language         TEXT    NOT NULL DEFAULT 'en',
            publisher        TEXT,
            publication_year INTEGER,
            shelf_id         INTEGER REFERENCES lms_shelves(id),
            copy_status      TEXT    NOT NULL DEFAULT 'active',
            notes            TEXT,
            created_at       TEXT    NOT NULL DEFAULT (datetime('now')),
            updated_at       TEXT    NOT NULL DEFAULT (datetime('now')),
            created_by       INTEGER REFERENCES users(id),
            updated_by       INTEGER REFERENCES users(id)
        );
        CREATE TABLE IF NOT EXISTS lms_members (
            id                   INTEGER PRIMARY KEY AUTOINCREMENT,
            member_code          TEXT    NOT NULL UNIQUE,
            full_name_en         TEXT    NOT NULL,
            full_name_am         TEXT    NOT NULL DEFAULT '',
            phone                TEXT,
            community_or_address TEXT,
            joined_on            TEXT    NOT NULL DEFAULT (date('now')),
            member_status        TEXT    NOT NULL DEFAULT 'active',
            notes                TEXT,
            user_id              INTEGER REFERENCES users(id),
            created_at           TEXT    NOT NULL DEFAULT (datetime('now')),
            updated_at           TEXT    NOT NULL DEFAULT (datetime('now'))
        );
        CREATE TABLE IF NOT EXISTS lms_loans (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            loan_code   TEXT    NOT NULL UNIQUE,
            book_id     INTEGER NOT NULL REFERENCES lms_books(id),
            member_id   INTEGER NOT NULL REFERENCES lms_members(id),
            borrowed_at TEXT    NOT NULL DEFAULT (datetime('now')),
            due_at      TEXT    NOT NULL,
            returned_at TEXT,
            issued_by   INTEGER REFERENCES users(id),
            received_by INTEGER REFERENCES users(id),
            issue_note  TEXT,
            return_note TEXT
        );
        CREATE TABLE IF NOT EXISTS lms_settings (
            key   TEXT PRIMARY KEY,
            value TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS lms_borrow_requests (
            id             INTEGER PRIMARY KEY AUTOINCREMENT,
            request_code   TEXT    NOT NULL UNIQUE,
            book_id        INTEGER NOT NULL REFERENCES lms_books(id),
            member_id      INTEGER NOT NULL REFERENCES lms_members(id),
            user_id        INTEGER NOT NULL REFERENCES users(id),
            status         TEXT    NOT NULL DEFAULT 'pending',
            queue_position INTEGER,
            request_note   TEXT,
            decision_note  TEXT,
            decided_by     INTEGER REFERENCES users(id),
            requested_at   TEXT    NOT NULL DEFAULT (datetime('now')),
            decided_at     TEXT
        );
    ''')

    conn.executescript('''
        CREATE INDEX IF NOT EXISTS idx_books_title_en  ON lms_books(title_en COLLATE NOCASE);
        CREATE INDEX IF NOT EXISTS idx_books_title_am  ON lms_books(title_am);
        CREATE INDEX IF NOT EXISTS idx_books_author    ON lms_books(author COLLATE NOCASE);
        CREATE INDEX IF NOT EXISTS idx_books_isbn      ON lms_books(isbn);
        CREATE INDEX IF NOT EXISTS idx_books_category  ON lms_books(category_id);
        CREATE INDEX IF NOT EXISTS idx_books_shelf     ON lms_books(shelf_id);
        CREATE INDEX IF NOT EXISTS idx_books_status    ON lms_books(copy_status);
        CREATE INDEX IF NOT EXISTS idx_members_name_en ON lms_members(full_name_en COLLATE NOCASE);
        CREATE INDEX IF NOT EXISTS idx_members_name_am ON lms_members(full_name_am);
        CREATE INDEX IF NOT EXISTS idx_members_phone   ON lms_members(phone);
        CREATE INDEX IF NOT EXISTS idx_members_status  ON lms_members(member_status);
        CREATE INDEX IF NOT EXISTS idx_loans_book      ON lms_loans(book_id);
        CREATE INDEX IF NOT EXISTS idx_loans_member    ON lms_loans(member_id);
        CREATE INDEX IF NOT EXISTS idx_loans_due       ON lms_loans(due_at);
        CREATE INDEX IF NOT EXISTS idx_loans_returned  ON lms_loans(returned_at);
        CREATE INDEX IF NOT EXISTS idx_audit_actor     ON audit_logs(actor_id);
        CREATE INDEX IF NOT EXISTS idx_audit_ts        ON audit_logs(timestamp);
        CREATE INDEX IF NOT EXISTS idx_req_book        ON lms_borrow_requests(book_id);
        CREATE INDEX IF NOT EXISTS idx_req_member      ON lms_borrow_requests(member_id);
        CREATE INDEX IF NOT EXISTS idx_req_user        ON lms_borrow_requests(user_id);
        CREATE INDEX IF NOT EXISTS idx_req_status      ON lms_borrow_requests(status);
    ''')

    # Seed
    for m in [
        ('LMS','Library Management System','የቤተ-መጻሕፍት አስተዳደር ሥርዓት',1,'active',1),
        ('SMS','Student Management System','የተማሪ አስተዳደር ሥርዓት',0,'coming_soon',2),
        ('TMS','Teacher Management System','የመምህር አስተዳደር ሥርዓት',0,'coming_soon',3),
    ]:
        conn.execute('INSERT OR IGNORE INTO module_registry (module_code,module_name_en,module_name_am,is_enabled,availability_status,sort_order) VALUES (?,?,?,?,?,?)', m)

    for k, v in [('loan_period_days','14'),('max_active_loans','3'),('due_soon_days','2'),
                 ('book_prefix','B'),('member_prefix','M'),('loan_prefix','L'),
                 ('library_name_en','Community Library'),('library_name_am','የማህበረሰብ ቤተ-መጻሕፍት')]:
        conn.execute('INSERT OR IGNORE INTO lms_settings (key,value) VALUES (?,?)', (k, v))

    for k, v in [('site_name_en','ጽርሐ ጽዮን'),('site_name_am','ጽርሐ ጽዮን'),('default_lang','en')]:
        conn.execute('INSERT OR IGNORE INTO settings (key,value) VALUES (?,?)', (k, v))

    for en, am in [('Fiction','ልቦለድ'),('Non-Fiction','ልቦለድ-ያልሆነ'),('Science','ሳይንስ'),
                   ('History','ታሪክ'),('Religion','ሃይማኖት'),('Health','ጤና'),
                   ('Agriculture','እርሻ'),('Law','ሕግ'),('Language','ቋንቋ'),('Children','ሕፃናት')]:
        conn.execute('INSERT OR IGNORE INTO lms_categories (name_en,name_am) VALUES (?,?)', (en, am))

    for en, am in [('Shelf A','መደርደሪያ ሀ'),('Shelf B','መደርደሪያ ለ'),
                   ('Shelf C','መደርደሪያ ሐ'),('Reference','ማጣቀሻ')]:
        conn.execute('INSERT OR IGNORE INTO lms_shelves (name_en,name_am) VALUES (?,?)', (en, am))

    from werkzeug.security import generate_password_hash
    if not conn.execute('SELECT id FROM users WHERE username=?', ('admin',)).fetchone():
        conn.execute(
            'INSERT INTO users (username,password_hash,display_name,role) VALUES (?,?,?,?)',
            ('admin', generate_password_hash('admin123'), 'Administrator', 'admin')
        )

    conn.commit()
    conn.close()
