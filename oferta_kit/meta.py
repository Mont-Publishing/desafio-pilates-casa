"""API de Conversões da Meta: Purchase enviado pelo servidor quando o Pix é confirmado.

Usa o mesmo event_id do Purchase do navegador (o id do pedido), então a Meta conta uma venda só.
Pixel 1 de meta.pixels usa META_CAPI_TOKEN; pixel 2 usa META_CAPI_TOKEN_2 (ou o primeiro token).
Falhas só vão para o log: nunca travam a venda.
"""
import hashlib
import time
import urllib.parse
from datetime import datetime

from . import config
from .http import requisitar

GRAPH = "https://graph.facebook.com/v24.0"


def _sha(v):
    return hashlib.sha256(str(v).strip().lower().encode()).hexdigest()


def destinos():
    if config.MODO_TESTE:  # testes não mandam eventos para o pixel real
        return []
    saida = []
    for i, pixel in enumerate(config.META_PIXELS[:2]):
        token = config.META_TOKENS[i] or config.META_TOKENS[0]
        if token:
            saida.append((pixel, token))
    return saida


def montar(pedido):
    r = pedido.get("rastreio") or {}
    nome = str(pedido.get("nome") or "").split()
    try:
        quando = int(datetime.fromisoformat(str(pedido.get("pago_em")).replace("Z", "+00:00")).timestamp())
    except ValueError:
        quando = int(time.time())
    user = {
        "client_ip_address": pedido.get("ip") or None,
        "client_user_agent": r.get("ua") or None,
        "fbp": r.get("fbp") or None,
        "fbc": r.get("fbc") or None,
        "em": [_sha(pedido["email"])] if pedido.get("email") else None,
        "ph": [_sha(pedido["whatsapp"])] if pedido.get("whatsapp") else None,
        "fn": [_sha(nome[0])] if nome else None,
        "ln": [_sha(nome[-1])] if len(nome) > 1 else None,
        "external_id": [_sha(pedido["id"])],
        "country": [_sha("br")],
    }
    corpo = {"data": [{
        "event_name": "Purchase",
        "event_time": quando,
        "event_id": pedido["id"],
        "action_source": "website",
        "event_source_url": r.get("url") or f"{config.SITE_URL}/pagamento",
        "user_data": {k: v for k, v in user.items() if v},
        "custom_data": {"value": int(pedido["valor_centavos"]) / 100, "currency": "BRL",
                        "content_ids": [f"{config.SLUG}-{i}" for i in pedido.get("itens") or []],
                        "content_type": "product", "order_id": pedido["id"]},
    }]}
    if config.META_TEST_EVENT_CODE:
        corpo["test_event_code"] = config.META_TEST_EVENT_CODE
    return corpo


def enviar_compra(pedido):
    """True se todos os pixels aceitaram (ou se não há pixel com token)."""
    alvos = destinos()
    if not alvos:
        return True
    corpo, ok = montar(pedido), True
    for pixel, token in alvos:
        try:
            st, resp = requisitar("POST", f"{GRAPH}/{pixel}/events?access_token={urllib.parse.quote(token)}", {}, corpo, timeout=8)
            if st >= 300:
                print(f"[meta] pixel {pixel} {st}: {resp}")
                ok = False
        except Exception as e:  # noqa: BLE001
            print(f"[meta] pixel {pixel}: {e}")
            ok = False
    return ok
