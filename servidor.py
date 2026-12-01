"""Servidor local del panel principal: sirve frontend/ e informes/ (solo lectura).

    python servidor.py [--puerto 8767] [--no-abrir]

Solo escucha en 127.0.0.1. Rutas:
    /frontend/..., /informes/...   páginas del proyecto (nada más se sirve: ni .env ni el código)
    GET  /api/etiquetas?symbol=NQ  rectas ya etiquetadas en el panel «Entrenamiento IA» (entrenamiento/etiquetas_rectas.json)
    POST /api/etiquetas            «Enviar»: añade la etiqueta y todas sus variables al JSON; solo acepta peticiones del propio panel
"""
import argparse
import json
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

import config

CARPETAS = {"frontend", "informes"}
MAX_CUERPO = 20_000   # bytes de una etiqueta (la nota es de 500 caracteres como máximo)


class Manejador(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(config.BASE_DIR), **kwargs)

    def end_headers(self):
        self.send_header("Cache-Control", "no-store")
        super().end_headers()

    def _json(self, codigo, objeto):
        cuerpo = json.dumps(objeto, ensure_ascii=False).encode("utf-8")
        self.send_response(codigo)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(cuerpo)))
        self.end_headers()
        self.wfile.write(cuerpo)

    def _origen_propio(self):
        """Solo atiende al panel servido por este mismo servidor (evita que otra web abierta en el navegador escriba en la base)."""
        puerto = self.server.server_address[1]
        validos = {f"127.0.0.1:{puerto}", f"localhost:{puerto}"}
        origen = self.headers.get("Origin")
        return self.headers.get("Host") in validos and (origen is None or origen in {f"http://{h}" for h in validos})

    def do_GET(self):
        url = urlparse(self.path)
        if url.path == "/api/etiquetas":
            if not self._origen_propio():
                return self._json(403, {"error": "origen no permitido"})
            from quant import etiquetas
            symbol = parse_qs(url.query).get("symbol", [config.SYMBOL])[0]
            if symbol not in [i["symbol"] for i in config.INSTRUMENTS]:
                return self._json(400, {"error": "instrumento desconocido"})
            try:
                return self._json(200, etiquetas.cargar(symbol))
            except Exception as e:
                return self._json(500, {"error": f"no se pudo leer el fichero de etiquetas: {e}"})
        if url.path == "/":
            self.send_response(302)
            self.send_header("Location", "/frontend/inicio.html")
            self.end_headers()
        elif url.path.strip("/").split("/")[0] in CARPETAS:
            super().do_GET()
        else:
            self.send_error(404)

    def do_POST(self):
        if urlparse(self.path).path != "/api/etiquetas":
            return self.send_error(404)
        if not self._origen_propio() or not self.headers.get("Content-Type", "").startswith("application/json"):
            return self._json(403, {"error": "origen no permitido"})
        try:
            largo = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            largo = -1
        if not 0 < largo <= MAX_CUERPO:
            return self._json(400, {"error": "cuerpo vacío o demasiado grande"})
        import db
        from quant import etiquetas
        try:
            etiqueta = etiquetas.validar(json.loads(self.rfile.read(largo)))
        except (ValueError, TypeError, AttributeError) as e:   # JSON mal formado o campos no válidos
            return self._json(400, {"error": str(e)})
        try:
            total = etiquetas.guardar(etiqueta, db.cargar_velas(etiqueta["symbol"], "H1"))
        except Exception as e:
            return self._json(500, {"error": f"no se pudo guardar: {e}"})
        self._json(200, {"ok": True, "total": total, "fichero": f"{etiquetas.RUTA.parent.name}/{etiquetas.RUTA.name}"})

    def log_message(self, *args):   # sin una línea por cada archivo servido
        pass


def servir(puerto=8767, abrir=True):
    """Arranca el servidor (bloquea hasta Ctrl+C) y abre el panel en Edge."""
    servidor = ThreadingHTTPServer(("127.0.0.1", puerto), Manejador)
    url = f"http://127.0.0.1:{puerto}/frontend/inicio.html"
    print(f"Panel principal: {url}  (Ctrl+C para parar)")
    if abrir:
        from utils.browser import open_in_edge
        open_in_edge(url)
    try:
        servidor.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        servidor.server_close()


def main():
    opciones = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    opciones.add_argument("--puerto", type=int, default=8767)
    opciones.add_argument("--no-abrir", action="store_true", help="no abrir el navegador")
    args = opciones.parse_args()
    servir(args.puerto, not args.no_abrir)


if __name__ == "__main__":
    main()
