"""Cliente HTTP mínimo (só biblioteca padrão)."""
import json
import urllib.error
import urllib.request


def requisitar(metodo, url, cabecalhos=None, corpo=None, timeout=20):
    dados = None
    cab = dict(cabecalhos or {})
    if corpo is not None:
        dados = json.dumps(corpo).encode("utf-8")
        cab.setdefault("Content-Type", "application/json")
    cab.setdefault("User-Agent", "dna-rubro-negro/1.0")
    req = urllib.request.Request(url, data=dados, headers=cab, method=metodo)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            st, bruto = r.status, r.read()
    except urllib.error.HTTPError as e:
        st, bruto = e.code, e.read()
    try:
        return st, json.loads(bruto.decode("utf-8")) if bruto else None
    except ValueError:
        return st, bruto.decode("utf-8", "replace")
