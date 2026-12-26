"""Configuração do kit. Dados da oferta vêm do oferta.json; segredos, das variáveis de ambiente (veja envs.py)."""
import json
import os
import re

from . import envs

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _env(nome, padrao=""):
    return (os.environ.get(nome) or padrao).strip()


def _ler_oferta():
    with open(os.path.join(RAIZ, "oferta.json"), encoding="utf-8") as f:
        return json.load(f)


OFERTA = _ler_oferta()
SLUG = re.sub(r"[^a-z0-9]+", "-", str(OFERTA.get("slug") or OFERTA["nome"]).lower()).strip("-")[:30]

_producao_vercel = _env("VERCEL_PROJECT_PRODUCTION_URL")
SITE_URL = (_env("SITE_URL") or (f"https://{_producao_vercel}" if _producao_vercel else "http://localhost:4173")).rstrip("/")

SUPABASE_URL = _env("SUPABASE_URL").rstrip("/")
SUPABASE_KEY = _env("SUPABASE_SERVICE_ROLE_KEY")

WOOVI_APP_ID = _env("WOOVI_APP_ID")
WOOVI_API_URL = _env("WOOVI_API_URL", "https://api.woovi.com").rstrip("/")
PIX_EXPIRA_SEGUNDOS = int(_env("PIX_EXPIRA_SEGUNDOS", "3600") or 3600)

RESEND_API_KEY = _env("RESEND_API_KEY")
EMAIL_REMETENTE = _env("EMAIL_REMETENTE", f"{OFERTA['nome']} <acesso@seudominio.com.br>")
EMAIL_SUPORTE = _env("EMAIL_SUPORTE", OFERTA.get("suporte", ""))

UTMIFY_API_TOKEN = _env("UTMIFY_API_TOKEN")
UTMIFY_TEST = _env("UTMIFY_TEST") == "1"

META_PIXELS = [str(p).strip() for p in (OFERTA.get("meta") or {}).get("pixels", []) if str(p).strip()]
META_TOKENS = [_env("META_CAPI_TOKEN"), _env("META_CAPI_TOKEN_2")]
META_TEST_EVENT_CODE = _env("META_TEST_EVENT_CODE")

WEBHOOK_PIX_GERADO = _env("WEBHOOK_PIX_GERADO")
WEBHOOK_COMPRA_APROVADA = _env("WEBHOOK_COMPRA_APROVADA")

CRON_SECRET = _env("CRON_SECRET")

MODO_TESTE = _env("MODO_TESTE") == "1"
NA_VERCEL = bool(os.environ.get("VERCEL"))

PASTA_DADOS = os.path.join(RAIZ, ".dados")
PASTA_ENTREGAS = os.path.join(RAIZ, "entregas")

CANAL = envs.canal(OFERTA)          # "email" ou "whatsapp" (entregue pelo parceiro)
EMAIL_ATIVO = envs.usa_email(OFERTA)  # False com "email": {"ativo": false}: não manda e-mail nem exige Resend
PEDE_WHATSAPP = envs.pede_whatsapp(OFERTA)
PARCEIRO_OBRIGATORIO = envs.parceiro_obrigatorio(OFERTA)


class ConfigFaltando(Exception):
    """Serviço obrigatório sem variável de ambiente em produção."""


def exigir(servico, configurado):
    # Na Vercel o disco é só leitura e o site é público: nada de modo simulado.
    if NA_VERCEL and not configurado:
        raise ConfigFaltando(f"{servico} não configurado: cadastre as variáveis na Vercel")


APP = OFERTA.get("app") or {}
APP_ATIVO = bool(APP.get("ativo"))


def itens_checkout():
    """Produto principal + extras do checkout, cada um com id, nome, preco (centavos) e entrega."""
    principal = dict(OFERTA["produto"])
    principal.setdefault("id", "principal")
    return [principal] + [dict(x) for x in OFERTA.get("extras", [])]


def itens():
    """Tudo que pode ser vendido: checkout + produtos que só existem na loja do app."""
    lista = itens_checkout()
    ids = {i["id"] for i in lista}
    if APP_ATIVO:
        for id_, prod in (APP.get("produtos") or {}).items():
            if id_ not in ids and isinstance(prod.get("preco"), int):
                lista.append({"id": id_, **prod})
    return lista


def produto_app(id_):
    """Item do catálogo + o que o app sabe dele (capa, conteúdo, porDia)."""
    base = item(id_)
    extra = (APP.get("produtos") or {}).get(id_) or {}
    if not base and not extra:
        return None
    return {"id": id_, **(base or {}), **extra}


def item(id_):
    return next((i for i in itens() if i["id"] == id_), None)


def preco_alternativo(chave):
    """Preço do produto principal com /pagamento?preco=<chave> (ex.: "back" na página de última chance). None se não houver."""
    valor = (OFERTA["produto"].get("precosAlternativos") or {}).get(str(chave or ""))
    return valor if isinstance(valor, int) and valor >= 100 else None


def preco(id_, pedido=None):
    """Preço do item, em centavos, no pedido: o principal pode ter vindo com preço alternativo."""
    it = item(id_) or {}
    if pedido and id_ == itens_checkout()[0]["id"]:
        alt = preco_alternativo(((pedido.get("dados") or {}) if isinstance(pedido.get("dados"), dict) else {}).get("preco"))
        if alt:
            return alt
    return int(it.get("preco") or 0)


def inclui(id_):
    """Pacote: item com "inclui": [ids]. Comprar o pacote libera esses itens. Lista vazia se não for pacote."""
    it = item(id_) or {}
    return [x for x in (it.get("inclui") or []) if isinstance(x, str) and x != id_]


def expandir(ids):
    """Itens comprados + o que os pacotes entre eles incluem, sem repetir."""
    saida = []
    for i in ids or []:
        for x in [i] + inclui(i):
            if x not in saida:
                saida.append(x)
    return saida


def falta_configurar():
    return envs.faltando(OFERTA, os.environ)
