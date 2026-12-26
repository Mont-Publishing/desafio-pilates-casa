"""Envio de vendas para a Utmify (Pix gerado = waiting_payment, Pix pago = paid).

Doc: POST https://api.utmify.com.br/api-credentials/orders, cabeçalho x-api-token.
O mesmo orderId é reenviado para mudar o status; createdAt tem que ser sempre o mesmo.
Falhas aqui nunca travam a venda: só vão para o log.
"""
import re
import traceback
import urllib.parse
from datetime import datetime, timezone

from . import config
from .http import requisitar

URL = "https://api.utmify.com.br/api-credentials/orders"
CAMPOS_UTM = ["src", "sck", "utm_source", "utm_campaign", "utm_medium", "utm_content", "utm_term"]


def _data(iso):
    if not iso:
        return None
    d = datetime.fromisoformat(str(iso).replace("Z", "+00:00"))
    return d.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


def _email_substituto(pedido):
    """A Utmify recusa e-mail vazio: checkout só com WhatsApp usa um e-mail fixo derivado do telefone."""
    host = urllib.parse.urlparse(config.SITE_URL).hostname or "cliente.com.br"
    host = host if "." in host and host != "localhost" else "cliente.com.br"
    return f"{re.sub(r'[^0-9]', '', str(pedido.get('whatsapp') or '')) or pedido['id'][:8]}@{host.removeprefix('www.')}"


def montar(pedido, status):
    total = int(pedido["valor_centavos"])
    taxa = round(total * float(config.OFERTA.get("taxaGatewayPercentual", 0)) / 100)
    utm = pedido.get("utm") or {}
    produtos = []
    for id_ in pedido.get("itens") or []:
        it = config.item(id_)
        if it:
            produtos.append({"id": f"{config.SLUG}-{it['id']}", "name": it["nome"], "planId": None,
                             "planName": None, "quantity": 1, "priceInCents": config.preco(it["id"], pedido)})
    corpo = {
        "orderId": pedido["id"],
        "platform": "Woovi",
        "paymentMethod": "pix",
        "status": status,
        "createdAt": _data(pedido["criado_em"]),
        "approvedDate": _data(pedido.get("pago_em")) if status == "paid" else None,
        "refundedAt": None,
        "customer": {
            "name": pedido["nome"], "email": pedido.get("email") or _email_substituto(pedido),
            "phone": pedido.get("whatsapp") or None, "document": pedido.get("cpf") or None,
            "country": "BR", "ip": pedido.get("ip") or "0.0.0.0",
        },
        "products": produtos,
        "trackingParameters": {c: (str(utm[c])[:250] if utm.get(c) else None) for c in CAMPOS_UTM},
        "commission": {"totalPriceInCents": total, "gatewayFeeInCents": taxa,
                       "userCommissionInCents": max(total - taxa, 1)},
    }
    if config.MODO_TESTE or config.UTMIFY_TEST:
        corpo["isTest"] = True
    return corpo


def enviar(pedido, status):
    if not config.UTMIFY_API_TOKEN:
        return False
    try:
        st, resp = requisitar("POST", URL, {"x-api-token": config.UTMIFY_API_TOKEN}, montar(pedido, status))
        if st >= 300:
            print(f"[utmify] {st}: {resp}")
            return False
        return True
    except Exception:
        traceback.print_exc()
        return False
