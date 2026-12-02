import sys

try:
    import pg8000.dbapi
    conn = pg8000.dbapi.connect(
        host='ep-proud-dust-bdaj457n-pooler.c-8.us-east-2.aws.neon.tech',
        port=5432,
        database='Library_mgt_System',
        user='neondb_owner',
        password='npg_gNoc1rj2QElk',
        ssl_context=True,
    )
    print("pg8000 connection: OK")

    cur = conn.cursor()
    cur.row_factory = pg8000.dbapi.DictRowFactory
    cur.execute("SELECT 1 AS val")
    row = cur.fetchone()
    print("Dict row test:", dict(row))

    cur.execute("SELECT COUNT(*) AS cnt FROM information_schema.tables WHERE table_schema='public'")
    row = cur.fetchone()
    print("Count row keys:", dict(row))

    conn.close()
    print("Basic pg8000 test: PASSED")
except Exception as e:
    print(f"FAILED: {e}")
    sys.exit(1)

# Now test Flask app init
import os
os.environ['DATABASE_URL'] = 'postgresql://neondb_owner:npg_gNoc1rj2QElk@ep-proud-dust-bdaj457n-pooler.c-8.us-east-2.aws.neon.tech/Library_mgt_System?sslmode=require'

try:
    from app import create_app
    app = create_app()
    print("Flask app + init_db: OK — all tables created in Neon")
except Exception as e:
    import traceback
    traceback.print_exc()
    print(f"Flask init FAILED: {e}")
    sys.exit(1)
