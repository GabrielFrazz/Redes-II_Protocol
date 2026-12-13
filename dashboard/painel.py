import argparse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from time import sleep

WEB = Path(__file__).parent / "web"
ROTAS = {"/": ("index.html", "text/html"), "/estilo.css": ("estilo.css", "text/css"),
         "/painel.js": ("painel.js", "text/javascript")}


class Painel(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path == "/metricas":
            tipo = "application/json"
            for tentativa in range(5):
                try:
                    corpo = self.server.metricas.read_bytes()
                    break
                except FileNotFoundError:
                    corpo = b"{}"
                    break
                except PermissionError:
                    if tentativa == 4:
                        self.send_error(503)
                        return
                    sleep(0.005)
        elif self.path in ROTAS:
            arquivo, tipo = ROTAS[self.path]
            corpo = (WEB / arquivo).read_bytes()
        else:
            self.send_error(404)
            return
        self.send_response(200)
        self.send_header("Content-Type", tipo + "; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(corpo)))
        self.end_headers()
        self.wfile.write(corpo)

    def log_message(self, *args):
        pass


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--porta", type=int, default=8080)
    parser.add_argument("--metricas", type=Path, default=Path("dados/laboratorio/metricas.json"))
    args = parser.parse_args()
    with ThreadingHTTPServer(("127.0.0.1", args.porta), Painel) as http:
        http.metricas = args.metricas
        print(f"http://127.0.0.1:{http.server_port}/", flush=True)
        try:
            http.serve_forever()
        except KeyboardInterrupt:
            pass
