from app import create_app

app = create_app()

# Render (and most PaaS) sit behind a TLS-terminating proxy that forwards
# requests over plain HTTP with an X-Forwarded-Proto: https header.
# ProxyFix makes Flask trust that header so request.is_secure is correct,
# url_for() builds https:// URLs, and the Secure cookie flag works properly.
import os
if os.environ.get('RENDER'):
    from werkzeug.middleware.proxy_fix import ProxyFix
    app.wsgi_app = ProxyFix(app.wsgi_app, x_proto=1, x_host=1)

if __name__ == '__main__':
    app.run(debug=True, host='127.0.0.1', port=5000)
