"""Extensão da oferta: oferta_ext.py na raiz do repositório (o `kit.py atualizar` nunca mexe nele).

Para ofertas com algo próprio (ex.: certificado personalizado do rubro-negro). Tudo é opcional:

    def dados_lead(corpo) -> dict
        Recebe o JSON de POST /api/lead (o funil manda antes do checkout) e devolve o que guardar
        em pedido["dados"]. Erro de validação: raise ValueError("mensagem para a pessoa").

    def ao_pagar(pedido) -> dict | None
        Roda uma vez, quando o pedido vira pago. O dict devolvido é juntado em pedido["dados"].

    def dados_publicos(pedido) -> dict
        O que GET /api/pedido mostra (ex.: modelo e nome do certificado na página de pagamento).

    def rota(metodo, partes, q, corpo, kit) -> resposta | None
        Rotas /api/ext/<partes...>. `kit` traz: Erro, json, arquivo, cliente_app(q), compras_de(cliente),
        pedidos_pagos(cliente), salvar_dados(pedido, dict). Devolva None para "não encontrado".
"""
import importlib.util
import os

from . import config

_mod = None
_carregado = False


def modulo():
    global _mod, _carregado
    if not _carregado:
        _carregado = True
        caminho = os.path.join(config.RAIZ, "oferta_ext.py")
        if os.path.exists(caminho):
            spec = importlib.util.spec_from_file_location("oferta_ext", caminho)
            _mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(_mod)
    return _mod


def tem(nome):
    m = modulo()
    return bool(m and callable(getattr(m, nome, None)))


def chamar(nome, *args):
    return getattr(modulo(), nome)(*args) if tem(nome) else None
