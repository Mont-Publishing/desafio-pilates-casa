"""Pix pela Woovi. Sem WOOVI_APP_ID (só no computador), simula as cobranças."""
import base64

from . import config
from .http import requisitar


class ErroWoovi(Exception):
    pass


def _cab():
    return {"Authorization": config.WOOVI_APP_ID}  # AppID cru, sem "Bearer"


def _qr_simulado():
    svg = ('<svg xmlns="http://www.w3.org/2000/svg" width="300" height="300"><rect width="300" height="300" fill="#fff"/>'
           '<rect x="20" y="20" width="260" height="260" fill="none" stroke="#000" stroke-width="8" stroke-dasharray="14 10"/>'
           '<text x="150" y="150" font-family="Arial" font-size="22" font-weight="700" text-anchor="middle">PIX DE TESTE</text></svg>')
    return "data:image/svg+xml;base64," + base64.b64encode(svg.encode()).decode()


def _comentario(texto):
    """A Woovi recusa emoji no comentário e trata travessões e outros símbolos tipográficos como emoji.
    Troca os traços e aspas por ASCII e tira qualquer caractere fora do Latin-1 (acentos ficam)."""
    for de, para in (("\u2014", "-"), ("\u2013", "-"), ("\u2012", "-"), ("\u2212", "-"), ("\u2018", "'"), ("\u2019", "'"),
                     ("\u201c", '"'), ("\u201d", '"'), ("\u2026", "..."), ("\u00a0", " "), ("\u2022", "-")):
        texto = texto.replace(de, para)
    texto = "".join(c for c in texto if ord(c) < 0x100 and (c.isprintable() or c == " "))
    return " ".join(texto.split())[:140]


def criar_cobranca(correlation_id, valor_centavos, comentario, cliente):
    config.exigir("Woovi (WOOVI_APP_ID)", bool(config.WOOVI_APP_ID))
    if not config.WOOVI_APP_ID:
        return {"brCode": f"PIX-SIMULADO-{correlation_id}-{valor_centavos}", "qrCodeImage": _qr_simulado()}
    corpo = {"correlationID": correlation_id, "value": int(valor_centavos),
             "comment": _comentario(comentario), "expiresIn": config.PIX_EXPIRA_SEGUNDOS}
    if cliente:
        corpo["customer"] = cliente
    url = f"{config.WOOVI_API_URL}/api/v1/charge"
    st, resp = requisitar("POST", url, _cab(), corpo)
    if st >= 300 and cliente:
        corpo.pop("customer", None)  # conta que exige CPF: cobra sem o bloco customer
        st, resp = requisitar("POST", url, _cab(), corpo)
    if st >= 300 or not isinstance(resp, dict):
        raise ErroWoovi(f"Woovi {st}: {resp}")
    ch = resp.get("charge") or {}
    return {"brCode": resp.get("brCode") or ch.get("brCode"), "qrCodeImage": ch.get("qrCodeImage")}


def status_cobranca(correlation_id):
    """'COMPLETED' quando pago; None se não deu para consultar (ou no modo simulado)."""
    if not config.WOOVI_APP_ID:
        return None
    st, resp = requisitar("GET", f"{config.WOOVI_API_URL}/api/v1/charge/{correlation_id}", _cab())
    if st >= 300 or not isinstance(resp, dict):
        return None
    return (resp.get("charge") or {}).get("status")
