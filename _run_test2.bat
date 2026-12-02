@echo off
set DATABASE_URL=postgresql://neondb_owner:npg_gNoc1rj2QElk@ep-proud-dust-bdaj457n-pooler.c-8.us-east-2.aws.neon.tech/Library_mgt_System?sslmode=require
python _test_pg.py > _test_output.txt 2>&1
