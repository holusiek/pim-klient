import os
from pathlib import Path
from dotenv import load_dotenv

load_dotenv(Path(__file__).with_name('.env'))

from pima import create_app


app = create_app()


if __name__ == "__main__":
    from waitress import serve
    default_host = '0.0.0.0' if os.environ.get('RAILWAY_ENVIRONMENT') else '127.0.0.1'
    host = os.environ.get('PIM_HOST', default_host)
    port = int(os.environ.get('PORT') or os.environ.get('PIM_PORT', '8000'))
    print(f'PIM 1.0.0 uruchomiony: {app.config["PUBLIC_URL"]} (port {port})', flush=True)
    serve(app, host=host, port=port, threads=8, clear_untrusted_proxy_headers=True)
