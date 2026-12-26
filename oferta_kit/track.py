"""Rastreamento próprio do funil: cada etapa vira uma linha em kit_eventos (o Mont Info monta o painel com ela).

Padrão das etapas (o mesmo em todas as ofertas; "ordem" põe o funil em sequência):
  visita        10   navegador  entrou no site (uma vez por sessão)
  <da oferta>   20+  navegador  etapas do oferta.json "track.etapas" (quiz, resultado, vídeo...), na ordem da lista
  lead          80   servidor   o funil guardou os dados da pessoa (/api/lead)
  checkout      85   navegador  abriu a página de pagamento
  pix_gerado    90   servidor   gerou um Pix novo
  pix_copiado   92   navegador  copiou o código do Pix
  pago         100   servidor   pagamento confirmado
  app          110   servidor   abriu o app de membros

Quem é quem: "visitante" (id anônimo guardado no navegador por 1 ano) e "sessao" (renova após 30 min parado).
O navegador manda os dois em todo fetch para /api/ (cabeçalhos x-kit-v e x-kit-s) e o pedido guarda os dois
em rastreio.v/rastreio.s, para o "pago" (que chega pelo webhook) cair no mesmo visitante.

Nunca atrapalha o funil: erro aqui só vai para o log, e sem a tabela o rastreamento se desliga sozinho.
"""
import json
import re
import traceback
import uuid

from . import config
from .http import requisitar
from .store import Supabase, banco

TABELA = "kit_eventos"
PADRAO = {
    "visita": ("Entrou no site", 10, "navegador"),
    "lead": ("Deixou os dados (lead)", 80, "servidor"),
    "checkout": ("Abriu o checkout", 85, "navegador"),
    "pix_gerado": ("Gerou o Pix", 90, "servidor"),
    "pix_copiado": ("Copiou o Pix", 92, "navegador"),
    "pago": ("Pagou", 100, "servidor"),
    "app": ("Abriu o app", 110, "servidor"),
}
NOME_RE = re.compile(r"^[a-z0-9_]{1,40}$")
ID_RE = re.compile(r"^[A-Za-z0-9_-]{8,40}$")
UTM = ("utm_source", "utm_medium", "utm_campaign", "utm_content", "utm_term")
_DESLIGADO = []


def ativo():
    return (config.OFERTA.get("track") or {}).get("ativo", True) is not False and not _DESLIGADO


def etapas_oferta():
    """{nome: (rótulo, ordem)} das etapas do oferta.json, na ordem da lista (20, 21, 22...) ou com "ordem" própria."""
    saida = {}
    for i, e in enumerate((config.OFERTA.get("track") or {}).get("etapas") or []):
        nome = str((e or {}).get("nome") or "")
        if NOME_RE.match(nome) and nome not in PADRAO:
            ordem = e.get("ordem") if isinstance(e.get("ordem"), int) else 20 + i
            saida[nome] = (str(e.get("rotulo") or nome)[:80], ordem)
    return saida


def catalogo():
    """Todas as etapas da oferta, em ordem: o que o painel usa para desenhar o funil."""
    todas = {n: (r, o) for n, (r, o, _) in PADRAO.items()}
    todas.update(etapas_oferta())
    if not config.APP_ATIVO:
        todas.pop("app", None)
    return [{"nome": n, "rotulo": r, "ordem": o} for n, (r, o) in sorted(todas.items(), key=lambda x: x[1][1])]


def _dispositivo(ua):
    ua = str(ua or "")
    if not ua:
        return None
    return "mobile" if re.search(r"Mobi|Android|iPhone|iPad", ua) else "desktop"


def _limpar_dados(d):
    if not isinstance(d, dict):
        return {}
    saida = {}
    for k, v in list(d.items())[:12]:
        k = str(k)[:40]
        if isinstance(v, bool) or v is None or (isinstance(v, (int, float)) and abs(v) < 1e12):
            saida[k] = v
        else:
            saida[k] = str(v)[:160]
    return saida if len(json.dumps(saida, ensure_ascii=False)) <= 2000 else {}


def _id(v):
    v = str(v or "")
    return v if ID_RE.match(v) else None


def _uuid(v):
    try:
        return str(uuid.UUID(str(v))) if v else None
    except ValueError:
        return None


def _inserir(linhas):
    if not linhas or not ativo():
        return
    try:
        db = banco(TABELA)
        if isinstance(db, Supabase):
            st, corpo = requisitar("POST", db.base, {**db.cab, "Prefer": "return=minimal"},
                                   [{"oferta": config.SLUG, **x} for x in linhas], timeout=4)
            if st >= 300:
                raise RuntimeError(f"Supabase {st}: {corpo}")
        else:
            for x in linhas:
                db.criar(x)
    except Exception as e:  # noqa: BLE001
        if TABELA in str(e) and ("404" in str(e) or "PGRST205" in str(e) or "does not exist" in str(e)):
            _DESLIGADO.append(True)
            print(f"[track] tabela {TABELA} não existe: rode o supabase/kit_schema.sql atualizado")
        else:
            traceback.print_exc()


def _linha(etapa, origem, visitante, sessao, utm=None, pagina=None, pedido_id=None, valor=None,
           ua=None, pais=None, dados=None):
    rotulo, ordem = ({n: (r, o) for n, (r, o, _) in PADRAO.items()} | etapas_oferta()).get(etapa, (etapa, None))
    utm = utm if isinstance(utm, dict) else {}
    return {"etapa": etapa, "rotulo": rotulo, "ordem": ordem, "origem": origem,
            "visitante": visitante, "sessao": sessao, "pedido_id": pedido_id,
            "valor_centavos": int(valor) if isinstance(valor, int) else None,
            "pagina": (str(pagina)[:200] if pagina else None),
            **{k: (str(utm.get(k))[:250] if utm.get(k) else None) for k in UTM},
            "dispositivo": _dispositivo(ua), "pais": (str(pais)[:2].upper() if pais else None),
            "dados": _limpar_dados(dados)}


def ids(cab, pedido=None):
    """(visitante, sessao) dos cabeçalhos do navegador ou, sem eles (webhook), do rastreio do pedido."""
    r = ((pedido or {}).get("rastreio") or {}) if isinstance((pedido or {}).get("rastreio"), dict) else {}
    cab = cab or {}
    return _id(cab.get("x-kit-v")) or _id(r.get("v")), _id(cab.get("x-kit-s")) or _id(r.get("s"))


def servidor(etapa, cab=None, pedido=None, valor=None, dados=None):
    """Etapa que só o servidor sabe com certeza (lead, Pix gerado, pago, app)."""
    if not ativo():
        return
    p = pedido or {}
    v, s = ids(cab, p)
    r = p.get("rastreio") if isinstance(p.get("rastreio"), dict) else {}
    ua = (cab or {}).get("user-agent") or r.get("ua")
    _inserir([_linha(etapa, "servidor", v, s, utm=p.get("utm"), pedido_id=_uuid(p.get("id")),
                     valor=valor, ua=ua, pais=(cab or {}).get("x-vercel-ip-country"), dados=dados)])


def r_track(corpo, cab):
    """POST /api/t  {v, s, utm, ev: [{e: etapa, p: pagina, id: pedido, d: {...}}]}: etapas vistas no navegador.
    Só aceita etapas do padrão que o navegador vê e as do oferta.json; o resto é ignorado."""
    v, s = _id(corpo.get("v")), _id(corpo.get("s"))
    if not v or not s or not ativo():
        return
    validas = {n for n, (_, _, o) in PADRAO.items() if o == "navegador"} | set(etapas_oferta())
    utm = corpo.get("utm") if isinstance(corpo.get("utm"), dict) else {}
    linhas = []
    for ev in (corpo.get("ev") or [])[:30]:
        if not isinstance(ev, dict) or ev.get("e") not in validas:
            continue
        linhas.append(_linha(ev["e"], "navegador", v, s, utm=utm, pagina=ev.get("p"), pedido_id=_uuid(ev.get("id")),
                             ua=cab.get("user-agent"), pais=cab.get("x-vercel-ip-country"), dados=ev.get("d")))
    _inserir(linhas)
