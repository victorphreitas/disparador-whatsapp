import os, sys
from urllib.parse import urlsplit
host = urlsplit(os.environ["WEBHOOK_PUBLIC_URL"]).hostname
print(f"[tunnel] domínio solicitado: {host} -> 127.0.0.1:8003", flush=True)
os.execvp("ngrok", ["ngrok", "http", "--url", f"https://{host}", "127.0.0.1:8003", "--log", "stdout", "--log-format", "logfmt"])
