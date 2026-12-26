"""Função única da Vercel: todas as rotas /api/* chegam aqui (ver vercel.json)."""
import os
import sys
from http.server import BaseHTTPRequestHandler

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from oferta_kit.app import tratar  # noqa: E402


class handler(BaseHTTPRequestHandler):
    def _rodar(self, metodo):
        caminho, _, query = self.path.partition("?")
        tamanho = int(self.headers.get("Content-Length") or 0)
        corpo = self.rfile.read(tamanho) if tamanho else b""
        status, cab, saida = tratar(metodo, caminho, query, corpo, dict(self.headers))
        self.send_response(status)
        for k, v in cab.items():
            self.send_header(k, v)
        self.send_header("Content-Length", str(len(saida)))
        self.end_headers()
        if metodo != "HEAD":
            self.wfile.write(saida)

    def do_GET(self):
        self._rodar("GET")

    def do_POST(self):
        self._rodar("POST")

    # PUT/PATCH/DELETE: só as rotas /api/ext/... da oferta usam (ex.: app próprio com API REST)
    def do_PUT(self):
        self._rodar("PUT")

    def do_PATCH(self):
        self._rodar("PATCH")

    def do_DELETE(self):
        self._rodar("DELETE")

    def do_HEAD(self):
        self._rodar("GET")
