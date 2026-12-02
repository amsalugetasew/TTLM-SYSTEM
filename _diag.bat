@echo off
python -c "import psycopg2; print('psycopg2 version:', psycopg2.__version__)" > _diag_output.txt 2>&1
python -c "import ssl; print('OpenSSL:', ssl.OPENSSL_VERSION)" >> _diag_output.txt 2>&1
python -c "import psycopg2; c=psycopg2.connect(host='ep-proud-dust-bdaj457n-pooler.c-8.us-east-2.aws.neon.tech',dbname='Library_mgt_System',user='neondb_owner',password='npg_gNoc1rj2QElk',sslmode='require',connect_timeout=10); print('OK'); c.close()" >> _diag_output.txt 2>&1
