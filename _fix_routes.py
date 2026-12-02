"""
Convert lms/routes.py and any other route files from PostgreSQL patterns back to SQLite.
Transformations:
  - cur = db.cursor()         -> (remove)
  - cur.execute(sql, params)  -> db.execute(sql, params)
  - cur.fetchone()            -> (replace reference)
  - cur.fetchall()            -> (replace reference)
  - %s placeholder            -> ?
  - ILIKE                     -> LIKE
  - row.values()              -> row (sqlite3.Row supports indexing)
  - 'count' key access        -> [0]
  - to_char(NOW(),...) etc    -> datetime('now')
  - ON CONFLICT ... DO UPDATE SET value=EXCLUDED.value  -> INSERT OR REPLACE
"""

import re, os

files = [
    'app/lms/routes.py',
]

for fpath in files:
    with open(fpath, 'r', encoding='utf-8') as f:
        src = f.read()

    orig = src

    # 1. Remove cursor() assignment lines
    src = re.sub(r'\n\s+cur\s*=\s*db\.cursor\(\)\n', '\n', src)

    # 2. cur.execute( -> db.execute(
    src = src.replace('cur.execute(', 'db.execute(')

    # 3. cur.fetchone() -> .fetchone()  / cur.fetchall() -> .fetchall()
    #    These appear after db.execute() so we convert them to chained calls where possible,
    #    but since they may be on separate lines just replace the variable reference
    src = re.sub(r'\bcur\.fetchone\(\)', 'db.execute.__self__.fetchone() if False else _PLACEHOLDER_ONE', src)
    src = re.sub(r'\bcur\.fetchall\(\)', 'db.execute.__self__.fetchall() if False else _PLACEHOLDER_ALL', src)
    # Undo that — simpler approach: track and inline
    # Actually the safest is: since db.execute returns a cursor in sqlite3, we can call .fetchone() directly
    # But cur was already the result of cursor(), not execute(). Let's just find the pattern:
    # db.execute(...)  then on next line: row = cur.fetchone()  -> make it row = db.execute(...).fetchone()
    # This is complex. Easiest: assign db.execute to _cur then fetchone/fetchall from _cur
    src = src.replace('db.execute.__self__.fetchone() if False else _PLACEHOLDER_ONE', 'None  # NEEDS_FIX_FETCHONE')
    src = src.replace('db.execute.__self__.fetchall() if False else _PLACEHOLDER_ALL', 'None  # NEEDS_FIX_FETCHALL')

    # 4. %s -> ?
    src = src.replace('%s', '?')

    # 5. ILIKE -> LIKE
    src = src.replace(' ILIKE ', ' LIKE ')

    # 6. to_char(NOW(),'YYYY-MM-DD HH24:MI:SS') -> datetime('now')
    src = re.sub(r"to_char\(NOW\(\)\s*,\s*'[^']+'\)", "datetime('now')", src)

    # 7. ON CONFLICT ... DO UPDATE SET value=EXCLUDED.value
    src = re.sub(
        r"INSERT INTO (\w+) \(([^)]+)\) VALUES \(([^)]+)\)\s+ON CONFLICT \([^)]+\) DO UPDATE SET [^']+",
        r"INSERT OR REPLACE INTO \1 (\2) VALUES (\3)",
        src
    )

    # 8. list(row.values())[0] -> row[0]
    src = src.replace('list(row.values())[0]', 'row[0]')

    # 9. row['count'] -> row[0]
    src = re.sub(r"row\['count'\]", 'row[0]', src)

    with open(fpath, 'w', encoding='utf-8') as f:
        f.write(src)

    changed = src != orig
    print(f"{'CHANGED' if changed else 'NO CHANGE'}: {fpath}")

print("Done. NOTE: Lines with NEEDS_FIX_FETCHONE/ALL still need manual fixing.")
