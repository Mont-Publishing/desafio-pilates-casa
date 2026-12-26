"""Webhooks para o parceiro de WhatsApp (recuperação e, nas ofertas com canalAcesso "whatsapp", a entrega).

A Woovi não manda nome nem telefone nos webhooks dela, então o kit manda os seus:
WEBHOOK_PIX_GERADO a cada Pix gerado e WEBHOOK_COMPRA_APROVADA a cada pagamento (com o link de acesso).
Sem a URL, no computador salva o envio em .dados/parceiro; na Vercel não envia (o /api/saude avisa).
Se o parceiro não responder 2xx, o envio é refeito pela rotina do cron.
"""
import json
import os
import time

from . import config
from .http import requisitar


def _base(p):
    nome = (p.get("nome") or "").strip()
    return {
        "oferta": config.SLUG, "pedido": p["id"], "nome": nome, "primeiro_nome": nome.split(" ")[0] if nome else "",
        "telefone": p.get("whatsapp"), "email": p.get("email"), "valor": int(p["valor_centavos"]) / 100,
        "produtos": config.expandir(p.get("itens") or []), "produto": config.OFERTA["produto"]["nome"],
    }


def _postar(url, corpo):
    if not url:
        if not config.NA_VERCEL:
            pasta = os.path.join(config.PASTA_DADOS, "parceiro")
            os.makedirs(pasta, exist_ok=True)
            with open(os.path.join(pasta, f"{time.time_ns()}-{corpo['evento']}.json"), "w", encoding="utf-8") as f:
                json.dump(corpo, f, ensure_ascii=False, indent=1)
        return True
    try:
        st, resp = requisitar("POST", url, {}, corpo, timeout=6)
        if st >= 300:
            print(f"[parceiro] {corpo['evento']} {st}: {resp}")
            return False
        return True
    except Exception as e:  # noqa: BLE001
        print(f"[parceiro] {corpo['evento']}: {e}")
        return False


def pix_gerado(p):
    return _postar(config.WEBHOOK_PIX_GERADO, {
        "evento": "pix_gerado", **_base(p), "status": "pendente", "pix_copia_cola": p.get("br_code"),
        "link_pagamento": f"{config.SITE_URL}/pagamento?id={p['id']}", "criado_em": p.get("criado_em"),
    })


def compra_aprovada(p, link_acesso):
    return _postar(config.WEBHOOK_COMPRA_APROVADA, {
        "evento": "compra_aprovada", **_base(p), "status": "pago", "canal_entrega": config.CANAL,
        "origem": p.get("origem") or "checkout", "link_acesso": link_acesso,
        "criado_em": p.get("criado_em"), "pago_em": p.get("pago_em"),
    })


def reenvio_acesso(cliente, link_acesso):
    """A pessoa pediu o link do app de novo ("esqueci o link"). Vai para a mesma URL da compra aprovada."""
    nome = (cliente.get("nome") or "").strip()
    return _postar(config.WEBHOOK_COMPRA_APROVADA, {
        "evento": "reenvio_acesso", "oferta": config.SLUG, "nome": nome, "primeiro_nome": nome.split(" ")[0] if nome else "",
        "telefone": cliente.get("whatsapp"), "email": cliente.get("email"), "link_acesso": link_acesso,
    })
