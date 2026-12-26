"""Extensão do kit para o Desafio Pilates em casa 50+.

O kit cuida de checkout, Pix, Utmify, Meta, parceiro e e-mail. Aqui fica só o que é desta oferta:
- upsell do cardápio (POST /api/ext/upsell): a página /finalizar-inscricao/ gera o Pix do cardápio com os
  dados da compra que acabou de ser paga, sem pedir nada de novo;
- o app original "Você ativa" (pasta pilates_app/), servido em app.DOMINIO, fala com /api/ext/... .
"""
import pilates_app


def rota(metodo, partes, q, corpo, kit):
    if partes == ["upsell"] and metodo == "POST":
        return _upsell(kit, corpo)
    return pilates_app.rota(metodo, partes, q, corpo, kit)


def ao_pagar(p):
    """Compra do desafio paga: cria (ou reaproveita) a conta da aluna no app."""
    return pilates_app.ao_pagar(p)


def _upsell(kit, corpo):
    base = kit.pedido(str(corpo.get("id") or ""))
    if base.get("status") != "pago" or "principal" not in (base.get("itens") or []):
        raise kit.Erro("Compra não encontrada. Fale com o suporte.", 404)
    # Clicou de novo: devolve o mesmo Pix (se ainda vale) ou avisa que já pagou.
    anterior = (base.get("dados") or {}).get("upsell")
    if anterior:
        try:
            p = kit.pedido(anterior)
        except kit.Erro:
            p = None
        if p and p["status"] == "pago":
            return kit.json({"id": p["id"], "pago": True, "valor": p["valor_centavos"]})
        if p and kit.pix_valido(p):
            return kit.json({"id": p["id"], "pago": False, "pix": kit.resumo_pix(p)})
    r = kit.novo_pedido(base, ["cardapio"], origem="upsell")
    kit.salvar_dados(base, {"upsell": r["id"]})
    return kit.json(r)
