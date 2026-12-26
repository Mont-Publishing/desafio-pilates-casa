"""App de membros (mesma base do /app-edna do retrato-amor).

- Cada comprador vira um cliente com um `ref` secreto: o link /app/?c=<ref> é o acesso dele, vale para sempre.
- Cada produto pago vira uma linha em kit_compras; o app só entrega conteúdo de produto comprado.
- Produto com `porDia` libera a parte 1 na hora e uma parte nova por dia, às 6h (Brasília).
- O conteúdo pago fica no oferta.json (só no servidor) e sai apenas pela API, para o dono.
"""
import os
import re
from datetime import datetime, timedelta, timezone

from . import config
from .store import agora_iso, banco, novo_ref

BRASILIA = timezone(timedelta(hours=-3))
REF_RE = re.compile(r"[A-Za-z0-9_-]{16,40}")
TIPOS = {"texto", "imagem", "audio", "video", "arquivo", "link", "ext"}


def contato_de(p):
    """Chave do cliente: e-mail nas ofertas por e-mail, WhatsApp nas ofertas por WhatsApp."""
    return (p.get("whatsapp") if config.CANAL == "whatsapp" else p.get("email")) or p.get("email") or p.get("whatsapp")


def cliente_por_ref(ref):
    if not REF_RE.fullmatch(str(ref or "")):
        return None
    return banco("kit_clientes").obter("ref", ref)


def link_app(cliente):
    return f"{config.SITE_URL}/app/?c={cliente['ref']}"


def liberar(p):
    """Pedido pago -> cliente (cria se for o primeiro) + uma compra por item. Pode rodar quantas vezes for preciso."""
    clientes = banco("kit_clientes")
    cliente = clientes.obter("id", p["cliente_id"]) if p.get("cliente_id") else None
    if not cliente:
        contato = contato_de(p)
        if not contato:
            return None
        cliente = clientes.obter("contato", contato)
        if not cliente:
            clientes.criar({"contato": contato, "ref": novo_ref(), "nome": p.get("nome") or "",
                            "email": p.get("email"), "whatsapp": p.get("whatsapp")}, ignorar_repetido="oferta,contato")
            cliente = clientes.obter("contato", contato)
        banco().atualizar(p["id"], {"cliente_id": cliente["id"]})
    compras = banco("kit_compras")
    comprados = p.get("itens") or []
    for id_ in config.expandir(comprados):  # item de pacote entra com valor vazio (o valor fica no pacote)
        it = config.item(id_) if id_ in comprados else None
        compras.criar({"cliente_id": cliente["id"], "produto": id_, "pedido_id": p["id"],
                       "valor_centavos": config.preco(id_, p) if it else None, "pago_em": p.get("pago_em") or agora_iso()},
                      ignorar_repetido="cliente_id,produto")
    return cliente


def compras_de(cliente):
    linhas = banco("kit_compras").listar({"cliente_id": f"eq.{cliente['id']}"}, 200, "pago_em.asc")
    return {c["produto"]: c["pago_em"] for c in linhas}


def partes_liberadas(pago_em, total):
    """Parte 1 na hora da compra; a partir daí, uma nova a cada dia às 6h de Brasília."""
    try:
        inicio = datetime.fromisoformat(str(pago_em).replace("Z", "+00:00")).astimezone(BRASILIA)
    except ValueError:
        return 1 if total else 0
    agora = datetime.now(BRASILIA)
    primeira_6h = inicio.replace(hour=6, minute=0, second=0, microsecond=0)
    if primeira_6h <= inicio:
        primeira_6h += timedelta(days=1)
    extras = 0 if agora < primeira_6h else (agora - primeira_6h).days + 1
    return max(0, min(total, 1 + extras))


def proxima_liberacao(pago_em, liberadas, total):
    if liberadas >= total:
        return None
    hoje_6h = datetime.now(BRASILIA).replace(hour=6, minute=0, second=0, microsecond=0)
    prox = hoje_6h if datetime.now(BRASILIA) < hoje_6h else hoje_6h + timedelta(days=1)
    return prox.isoformat()


def a_venda(compras):
    """Produtos do app com preço que a pessoa ainda não tem (e que não estão marcados venda: false)."""
    saida = []
    for it in config.itens():
        prod = config.produto_app(it["id"]) or {}
        if it["id"] not in compras and prod.get("venda", True) and isinstance(it.get("preco"), int):
            if any(x in compras for x in config.inclui(it["id"])):
                continue  # pacote: só aparece para quem ainda não tem nada dele
            saida.append(it["id"])
    return saida


def _bloco_publico(bloco, ref, produto, dia, i):
    tipo = bloco.get("tipo") if bloco.get("tipo") in TIPOS else "texto"
    b = {"tipo": tipo}
    for k in ("titulo", "texto", "rotulo", "legenda", "componente"):
        if bloco.get(k):
            b[k] = str(bloco[k])
    if tipo == "ext":  # componente da extensão da oferta (ex.: certificado); ele busca os dados em /api/ext/...
        b["produto"] = produto
        if isinstance(bloco.get("opcoes"), dict):
            b["opcoes"] = bloco["opcoes"]
        return b
    if tipo in ("imagem", "audio", "video", "arquivo", "link"):
        if bloco.get("arquivo") or bloco.get("storage"):
            b["src"] = f"/api/app/midia?c={ref}&p={produto}&d={dia}&i={i}"  # passa pela checagem de compra
        elif bloco.get("url"):
            b["src"] = str(bloco["url"])
    return b


def _blocos(lista, ref, produto, dia):
    return [_bloco_publico(b, ref, produto, dia, i) for i, b in enumerate(lista or []) if isinstance(b, dict)]


def conteudo(cliente, compras):
    """Conteúdo de cada produto comprado; das partes por dia, só as já liberadas."""
    saida = {}
    for id_, pago_em in compras.items():
        prod = config.produto_app(id_)
        if not prod or config.inclui(id_):  # pacote: o conteúdo está nos itens dele
            continue
        blocos = prod.get("conteudo")
        if blocos is None:  # produto sem conteúdo no app: usa a entrega do checkout
            ent = prod.get("entrega") or {}
            blocos = [{"tipo": "arquivo" if ent.get("tipo") == "arquivo" else "link",
                       "arquivo": ent.get("arquivo"), "url": ent.get("url"),
                       "rotulo": ent.get("rotulo") or ("BAIXAR" if ent.get("tipo") == "arquivo" else "ACESSAR")}] \
                if ent.get("arquivo") or ent.get("url") else []  # só porDia, sem entrega: nada fora das partes
        item = {"blocos": _blocos(blocos, cliente["ref"], id_, "-")}
        partes = prod.get("porDia") or []
        if partes:
            n = partes_liberadas(pago_em, len(partes))
            item["porDia"] = {
                "total": len(partes), "liberadas": n, "proxima": proxima_liberacao(pago_em, n, len(partes)),
                "partes": [{"titulo": parte.get("titulo") or f"Dia {d + 1}",
                            "blocos": _blocos(parte.get("conteudo"), cliente["ref"], id_, d)}
                           for d, parte in enumerate(partes[:n])],
            }
        saida[id_] = item
    return saida


def bloco_midia(cliente, compras, produto, dia, i):
    """Bloco com arquivo/storage que esta pessoa pode abrir agora (ou None)."""
    if produto not in compras:
        return None
    prod = config.produto_app(produto) or {}
    try:
        i = int(i)
        if dia in ("-", "", None):
            lista = prod.get("conteudo")
            if lista is None:
                ent = prod.get("entrega") or {}
                lista = [{"tipo": "arquivo", "arquivo": ent.get("arquivo")}] if ent.get("tipo") == "arquivo" else []
        else:
            d = int(dia)
            partes = prod.get("porDia") or []
            if d >= partes_liberadas(compras[produto], len(partes)):
                return None
            lista = partes[d].get("conteudo") or []
        return lista[i] if 0 <= i < len(lista) else None
    except (ValueError, IndexError, TypeError):
        return None


def caminho_arquivo(nome):
    nome = os.path.basename(str(nome or ""))
    caminho = os.path.join(config.PASTA_ENTREGAS, nome)
    return caminho if nome and os.path.isfile(caminho) else None


def pode_enviar_link(cliente):
    """No máximo um link a cada 2 minutos por pessoa (evita abuso do 'esqueci o link')."""
    ult = cliente.get("link_enviado_em")
    if ult:
        try:
            if datetime.now(timezone.utc) - datetime.fromisoformat(str(ult).replace("Z", "+00:00")) < timedelta(minutes=2):
                return False
        except ValueError:
            pass
    return bool(banco("kit_clientes").atualizar(cliente["id"], {"link_enviado_em": agora_iso()}))
