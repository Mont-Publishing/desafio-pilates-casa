"""Servidor local da oferta (mesmas rotas da Vercel).

Uso:  MODO_TESTE=1 python3 dev_kit.py   ->  http://localhost:4173
Lê o .env da oferta. Sem as chaves, usa arquivo local, Pix simulado e e-mails/WhatsApp salvos em .dados/.
Projetos Vite/React: rode `npm run build` antes; o site é servido de dist/.
"""
import json
import os
import re
import sys
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

RAIZ = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, RAIZ)

# Usa as chaves do .env (as do terminal têm prioridade). Com MODO_TESTE=1, o que estiver vazio é simulado.
if os.path.exists(os.path.join(RAIZ, ".env")):
    for _l in open(os.path.join(RAIZ, ".env"), encoding="utf-8"):
        _k, _, _v = _l.strip().partition("=")
        if _k and not _k.startswith("#") and _v.strip():
            os.environ.setdefault(_k.strip(), _v.strip().strip('"').strip("'"))

from oferta_kit import config  # noqa: E402
from oferta_kit.app import tratar  # noqa: E402

publico = json.load(open(os.path.join(RAIZ, ".kit.json")))["publico"]
if publico == "public" and os.path.isdir(os.path.join(RAIZ, "dist")):
    publico = "dist"
PASTA = os.path.join(RAIZ, publico)

# Rewrites do vercel.json, para o teste local seguir a Vercel.
# Simples (origem sem parâmetros, sem condição): valem antes dos arquivos, como sempre foi aqui.
# Com parâmetros (/:nome, /:nome*) ou condição de domínio (has/missing host, ex.: app.dominio): valem
# quando não há arquivo no caminho, como na Vercel. No computador, teste o domínio com app.localhost:4173.
REWRITES, REWRITES_PADRAO = {}, []


def _padrao(fonte):
    """Subconjunto do path-to-regexp da Vercel: /:nome, /:nome*, /:nome+ e grupos (regex)."""
    rx = ""
    for parte in re.split(r"(:[A-Za-z_]\w*[*+?]?|\([^)]*\))", fonte):
        if parte.startswith(":"):
            nome, mod = re.match(r":(\w+)([*+?]?)", parte).groups()
            rx += f"(?P<{nome}>.*)" if mod == "*" else f"(?P<{nome}>.+)" if mod == "+" else f"(?P<{nome}>[^/]+)"
        elif parte.startswith("("):
            rx += parte
        else:
            rx += re.escape(parte)
    return re.compile(rx)


def _condicoes_ok(r, host):
    for chave, quer in (("has", True), ("missing", False)):
        for c in r.get(chave) or []:
            bate = c.get("type") == "host" and bool(re.fullmatch(str(c.get("value") or ""), host))
            if c.get("type") != "host" or bate != quer:
                return False
    return True


if os.path.exists(os.path.join(RAIZ, "vercel.json")):
    for _r in json.load(open(os.path.join(RAIZ, "vercel.json"), encoding="utf-8")).get("rewrites", []):
        _de, _para = str(_r.get("source") or ""), str(_r.get("destination") or "")
        if not _para.startswith("/") or _para.startswith("/api"):
            continue
        if ":" not in _de and "(" not in _de and not _r.get("has") and not _r.get("missing"):
            REWRITES[_de] = _para
        else:
            REWRITES_PADRAO.append((_padrao(_de), _para, _r))


def _reescrever(caminho, host):
    """Destino do primeiro rewrite com parâmetros/condição que bate com o caminho e o domínio (ou None)."""
    for rx, para, r in REWRITES_PADRAO:
        m = rx.fullmatch(caminho)
        if m and _condicoes_ok(r, host):
            for nome, valor in m.groupdict().items():
                para = re.sub(rf":{nome}[*+?]?", (valor or "").replace("\\", ""), para)
            return para
    return None


class Dev(SimpleHTTPRequestHandler):
    def __init__(self, *a, **k):
        super().__init__(*a, directory=PASTA, **k)

    def _api(self, metodo):
        caminho, _, query = self.path.partition("?")
        n = int(self.headers.get("Content-Length") or 0)
        status, cab, corpo = tratar(metodo, caminho, query, self.rfile.read(n) if n else b"", dict(self.headers))
        self.send_response(status)
        for k, v in cab.items():
            self.send_header(k, v)
        self.send_header("Content-Length", str(len(corpo)))
        self.end_headers()
        self.wfile.write(corpo)

    def do_GET(self):
        if self.path.startswith("/api/"):
            return self._api("GET")
        caminho = self.path.split("?")[0]
        if caminho in ("/pagamento", "/pagamento/"):
            self.path = (config.OFERTA.get("checkout") or {}).get("pagina") or "/_kit/pagamento.html"
        elif caminho.startswith("/acesso/"):
            self.path = "/_kit/acesso.html"
        elif caminho in ("/app", "/app/"):
            self.path = "/_kit/app/index.html"
        elif caminho in ("/app/login", "/app/login/"):
            self.path = "/_kit/app/login.html"
        elif caminho in REWRITES:  # rotas próprias da oferta no vercel.json (ex.: /quiz -> /quiz.html)
            self.path = REWRITES[caminho]
        elif REWRITES_PADRAO and not os.path.isfile(os.path.join(PASTA, caminho.lstrip("/"))):
            host = str(self.headers.get("Host") or "").split(":")[0].lower()
            destino = _reescrever(caminho, host)
            if destino:
                self.path = destino
        return super().do_GET()

    def end_headers(self):
        if not self.path.startswith("/api/"):
            self.send_header("Cache-Control", "no-cache")  # no computador: editou, recarregou, vê a versão nova
        super().end_headers()

    def do_POST(self):
        if self.path.startswith("/api/"):
            return self._api("POST")
        self.send_error(405)

    def do_PUT(self):
        return self._api("PUT") if self.path.startswith("/api/") else self.send_error(405)

    def do_PATCH(self):
        return self._api("PATCH") if self.path.startswith("/api/") else self.send_error(405)

    def do_DELETE(self):
        return self._api("DELETE") if self.path.startswith("/api/") else self.send_error(405)


if __name__ == "__main__":
    porta = int(os.environ.get("PORT", "4173"))
    print(f"http://localhost:{porta}  (pasta: {publico}/)")
    ThreadingHTTPServer(("", porta), Dev).serve_forever()
