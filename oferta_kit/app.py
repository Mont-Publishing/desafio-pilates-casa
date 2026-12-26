"""Rotas /api/* do kit. `tratar()` é usada pela função da Vercel (api/index.py) e pelo dev_kit.py."""
import hmac
import json
import mimetypes
import os
import re
import secrets
import traceback
import urllib.parse
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

from . import config, envio, extensao, membros, meta, parceiro, utmify, woovi, track
from .store import agora_iso, banco

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[a-zA-Z]{2,}$")
UTM_ACEITAS = set(utmify.CAMPOS_UTM) | {"fbclid", "gclid", "xcod"}


class Erro(Exception):
    def __init__(self, mensagem, status=400):
        super().__init__(mensagem)
        self.status = status


def _json(dados, status=200):
    return status, {"Content-Type": "application/json; charset=utf-8", "Cache-Control": "no-store"}, \
        json.dumps(dados, ensure_ascii=False).encode("utf-8")


def telefone(valor):
    """Só dígitos, com 55 na frente. None se não parecer celular brasileiro."""
    d = re.sub(r"\D", "", str(valor or ""))
    if len(d) in (10, 11):
        d = "55" + d
    return d if len(d) in (12, 13) and d.startswith("55") else None


def _quando(iso):
    try:
        return datetime.fromisoformat(str(iso).replace("Z", "+00:00"))
    except ValueError:
        return None


def _paralelo(*tarefas):
    """Roda os efeitos colaterais juntos (a função da Vercel congela depois da resposta, então espera todos)."""
    tarefas = [t for t in tarefas if t]
    if not tarefas:
        return
    with ThreadPoolExecutor(max_workers=len(tarefas)) as ex:
        for f in [ex.submit(t) for t in tarefas]:
            try:
                f.result()
            except Exception:  # noqa: BLE001
                traceback.print_exc()


def _uma_vez(p, flag, acao):
    """Reserva a flag no banco (só uma execução ganha), roda `acao` e devolve a flag se a ação falhou com certeza."""
    def rodar():
        if p.get(flag) or not banco().atualizar(p["id"], {flag: True}, {flag: "eq.false"}):
            return
        try:
            ok = acao()
        except Exception:  # noqa: BLE001
            traceback.print_exc()
            ok = False
        if ok is False:
            banco().atualizar(p["id"], {flag: False})
    return rodar


def _pedido(id_):
    try:
        uuid.UUID(str(id_))
    except ValueError:
        raise Erro("Pedido não encontrado.", 404)
    p = banco().obter("id", id_)
    if not p:
        raise Erro("Pedido não encontrado.", 404)
    return p


def _pedido_token(token):
    if not re.fullmatch(r"[A-Za-z0-9_-]{8,64}", token or ""):
        raise Erro("Acesso não encontrado.", 404)
    p = banco().obter("token", token)
    if not p or p.get("status") != "pago":
        raise Erro("Acesso não encontrado.", 404)
    return p


def _pix_valido(p, folga_min=2):
    exp = _quando(p.get("pix_expira_em"))
    return bool(p.get("br_code") and exp and exp > datetime.now(timezone.utc) + timedelta(minutes=folga_min))


def _resumo_pix(p):
    return {"brCode": p["br_code"], "qrCodeImage": p["qr_code_image"], "valor": p["valor_centavos"],
            "expiraEm": p["pix_expira_em"]}


def _link_acesso(p, cliente=None):
    """Com app: o link pessoal do app (/app/?c=...). Sem app: a página /acesso/<token>."""
    if config.APP_ATIVO:
        cliente = cliente or (banco("kit_clientes").obter("id", p["cliente_id"]) if p.get("cliente_id") else None)
        if cliente:
            return membros.link_app(cliente)
    return f"{config.SITE_URL}/acesso/{p['token']}"


def _pedido_da_cobranca(corr):
    """Só aceita cobranças desta oferta: '<slug>-<uuid do pedido>-<aleatório>'."""
    if not corr or not corr.startswith(config.SLUG + "-"):
        return None
    m = re.search(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", corr[len(config.SLUG) + 1:])
    return banco().obter("id", m.group(0)) if m else None


# ---------- efeitos de cada etapa ----------

def pos_pix(p):
    # O parceiro recebe o Pix uma vez por pedido (é ele quem faz a recuperação no WhatsApp).
    _paralelo(
        lambda: utmify.enviar(p, "waiting_payment"),
        _uma_vez(p, "parceiro_pix", lambda: parceiro.pix_gerado(p)) if p.get("whatsapp") else None,
    )


def confirmar_pagamento(corr):
    p = _pedido_da_cobranca(corr)
    if not p:
        return None
    if p["status"] != "pago":
        cob = (p.get("cobrancas") or {}).get(corr) or {"itens": p.get("itens"), "valor": p.get("valor_centavos")}
        pago = {"status": "pago", "token": secrets.token_urlsafe(12), "pago_em": agora_iso(),
                "correlation_id": corr, "itens": cob["itens"], "valor_centavos": cob["valor"]}
        extra = extensao.chamar("ao_pagar", {**p, **pago})  # ex.: número de edição do certificado
        if isinstance(extra, dict) and extra:
            pago["dados"] = {**(p.get("dados") or {}), **extra}
        novo = banco().atualizar(p["id"], pago, {"status": "neq.pago"})
        p = novo or banco().obter("id", p["id"])
        if novo:  # só quem virou o status registra (webhook, consulta e cron podem chegar juntos)
            track.servidor("pago", pedido=p, valor=p.get("valor_centavos"), dados={"origem": p.get("origem") or "checkout"})
    pos_pagamento(p)
    return p


def pos_pagamento(p):
    """Utmify, Meta, e-mail e parceiro: cada um uma única vez (webhook, consulta e cron podem chegar juntos).

    canalAcesso "email": o kit manda o link de acesso pelo Resend.
    canalAcesso "whatsapp": o parceiro recebe a compra aprovada com o link de acesso e entrega no WhatsApp.
    """
    if p.get("status") != "pago":
        return
    cliente = membros.liberar(p) if config.APP_ATIVO else None  # antes de avisar: o link já é o do app
    if cliente:
        p["cliente_id"] = cliente["id"]  # quem chamou (status/webhook) usa o mesmo dict para montar o destino
    link = _link_acesso(p, cliente)
    itens = [config.item(i) for i in p.get("itens") or [] if config.item(i)]

    def email():
        if not (config.EMAIL_ATIVO and p.get("email")):
            return True
        assunto = config.OFERTA.get("email", {}).get("assunto", f"Seu acesso a {config.OFERTA['nome']} chegou!")
        return envio.enviar(p["email"], assunto, envio.html_acesso(p["nome"], link, itens))

    _paralelo(
        _uma_vez(p, "utmify_pago", lambda: utmify.enviar(p, "paid") or not config.UTMIFY_API_TOKEN),
        _uma_vez(p, "meta_enviado", lambda: meta.enviar_compra(p)),
        _uma_vez(p, "email_enviado", email),
        _uma_vez(p, "parceiro_pago", lambda: parceiro.compra_aprovada(p, link)),
    )


# ---------- rotas ----------

def r_pix(corpo, ip, cab):
    # Sem como entregar, não cobra: melhor o checkout avisar "manutenção" do que vender sem entregar.
    if config.CANAL == "whatsapp":
        if config.PARCEIRO_OBRIGATORIO:  # "parceiro": {"obrigatorio": false}: o app entrega mesmo sem o parceiro
            config.exigir("Parceiro (WEBHOOK_COMPRA_APROVADA)", bool(config.WEBHOOK_COMPRA_APROVADA))
    elif config.EMAIL_ATIVO:  # com "email": {"ativo": false} a pessoa recebe o acesso só no app, logo após pagar
        config.exigir("Resend (RESEND_API_KEY)", bool(config.RESEND_API_KEY))
    ck = config.OFERTA.get("checkout", {})
    pede_email = "obrigatorio" if config.CANAL == "email" else ck.get("pedirEmail", "nao")
    pede_whats = "obrigatorio" if config.CANAL == "whatsapp" else ck.get("pedirWhatsapp", "opcional")
    nome = re.sub(r"\s+", " ", str(corpo.get("nome") or "")).strip()[:80]
    email = str(corpo.get("email") or "").strip().lower()[:120] if pede_email != "nao" else ""
    fone_bruto = re.sub(r"\D", "", str(corpo.get("whatsapp") or ""))
    fone = telefone(fone_bruto) if pede_whats != "nao" else None
    cpf = re.sub(r"\D", "", str(corpo.get("cpf") or ""))
    if len(nome) < 2:
        raise Erro("Digite seu nome.")
    if (pede_email == "obrigatorio" or email) and not EMAIL_RE.match(email):
        raise Erro("Digite um e-mail válido.")
    if (pede_whats == "obrigatorio" or fone_bruto) and pede_whats != "nao" and not fone:
        raise Erro("Digite seu WhatsApp com DDD.")
    if (cpf and len(cpf) != 11) or (ck.get("pedirCpf") == "obrigatorio" and len(cpf) != 11):
        raise Erro("Digite um CPF válido.")
    # "checkout": false = extra vendido só pela oferta (ex.: upsell depois da compra), fora do checkout
    extras_validos = {x["id"] for x in config.OFERTA.get("extras", []) if x.get("checkout") is not False}
    itens = [config.itens()[0]["id"]] + [i for i in dict.fromkeys(corpo.get("extras") or []) if i in extras_validos]
    dentro_de_pacote = {x for i in itens for x in config.inclui(i)}
    itens = [i for i in itens if i not in dentro_de_pacote]  # pacote marcado: não cobra de novo o que ele já traz
    chave_preco = str(corpo.get("preco") or "")[:30] if config.preco_alternativo(corpo.get("preco")) else ""
    valor = sum(config.preco(i, {"dados": {"preco": chave_preco}}) for i in itens)
    utm = {k: str(v)[:250] for k, v in (corpo.get("utm") or {}).items() if k in UTM_ACEITAS and v}
    m = corpo.get("meta") if isinstance(corpo.get("meta"), dict) else {}
    rastreio = {
        "fbp": m.get("fbp") if re.fullmatch(r"fb\.\d\.\d+\.\d+", str(m.get("fbp") or "")) else None,
        "fbc": str(m.get("fbc"))[:250] if re.fullmatch(r"fb\.\d\.\d+\..+", str(m.get("fbc") or "")) else None,
        "ua": str(cab.get("user-agent") or "")[:250] or None,
        "url": str(m.get("url") or cab.get("referer") or "")[:250] or None,
    }

    p = None
    if corpo.get("id"):
        try:
            p = _pedido(corpo["id"])
        except Erro:
            p = None
    if p and p["status"] == "pago":
        return _json({"id": p["id"], "pago": True, "token": p["token"], "destino": _destino(p)})
    rastreio["v"], rastreio["s"] = track.ids(cab, p)  # o "pago" do webhook cai no mesmo visitante
    dados = {"nome": nome, "email": email or None, "whatsapp": fone, "cpf": cpf or None,
             "itens": itens, "valor_centavos": valor, "ip": ip, "rastreio": rastreio}
    if utm:
        dados["utm"] = utm
    extras_pedido = dict((p or {}).get("dados") or {}) if isinstance((p or {}).get("dados"), dict) else {}
    if chave_preco or "preco" in extras_pedido:  # preço alternativo (?preco=back) fica no pedido
        extras_pedido.pop("preco", None)
        if chave_preco:
            extras_pedido["preco"] = chave_preco
        dados["dados"] = extras_pedido
    if (p and p.get("valor_centavos") == valor and p.get("itens") == itens and p.get("email") == dados["email"]
            and p.get("whatsapp") == fone and _pix_valido(p)):
        return _json({"id": p["id"], "pago": False, "pix": _resumo_pix(p)})
    if p:
        p = banco().atualizar(p["id"], dados, {"status": "neq.pago"}) or p
    else:
        p = banco().criar({"oferta": config.SLUG, **dados})
    p = _gerar_pix(p, itens, valor)
    track.servidor("pix_gerado", cab, p, valor=valor, dados={"origem": "checkout", "itens": ",".join(itens)})
    return _json({"id": p["id"], "pago": False, "pix": _resumo_pix(p)})


def _gerar_pix(p, itens, valor):
    """Cria a cobrança na Woovi para o pedido e avisa Utmify/parceiro (Pix gerado)."""
    corr = f"{config.SLUG}-{p['id']}-{secrets.token_hex(3)}"
    cliente = {"name": p["nome"]}
    if p.get("email"):
        cliente["email"] = p["email"]
    if p.get("whatsapp"):
        cliente["phone"] = p["whatsapp"]
    if len(p.get("cpf") or "") == 11:
        cliente["taxID"] = p["cpf"]
    try:
        ch = woovi.criar_cobranca(corr, valor, f"{config.OFERTA['nome']} - pedido {p['id'][:8]}", cliente)
    except woovi.ErroWoovi:
        traceback.print_exc()
        raise Erro("Não foi possível gerar o Pix agora. Tente de novo em instantes.", 502)
    cobrancas = dict(p.get("cobrancas") or {})
    cobrancas[corr] = {"itens": itens, "valor": valor}
    agora = datetime.now(timezone.utc)
    p = banco().atualizar(p["id"], {
        "status": "aguardando_pagamento", "correlation_id": corr, "cobrancas": cobrancas,
        "br_code": ch["brCode"], "qr_code_image": ch["qrCodeImage"], "pix_criado_em": agora.isoformat(),
        "pix_expira_em": (agora + timedelta(seconds=config.PIX_EXPIRA_SEGUNDOS)).isoformat(),
    }, {"status": "neq.pago"}) or banco().obter("id", p["id"])
    pos_pix(p)
    return p


def r_pedido(q):
    p = _pedido(q.get("id", ""))
    resp = {"id": p["id"], "status": p["status"], "nome": p["nome"], "email": p.get("email") or "",
            "whatsapp": p.get("whatsapp") or "", "itens": p.get("itens") or [], "valor": p.get("valor_centavos"),
            "preco": ((p.get("dados") or {}) if isinstance(p.get("dados"), dict) else {}).get("preco") or ""}
    if p["status"] == "pago":
        resp["token"] = p["token"]
        resp["destino"] = _destino(p)
    elif _pix_valido(p):
        resp["pix"] = _resumo_pix(p)
    if extensao.tem("dados_publicos"):  # o que a página de pagamento própria da oferta pode mostrar
        resp["dados"] = extensao.chamar("dados_publicos", p)
    return _json(resp)


def _conferir_na_woovi(p):
    if p["status"] != "pago" and p.get("correlation_id") and woovi.status_cobranca(p["correlation_id"]) == "COMPLETED":
        p = confirmar_pagamento(p["correlation_id"]) or p
    return p


def r_status(q):
    p = _conferir_na_woovi(_pedido(q.get("id", "")))
    if p["status"] == "pago":
        pos_pagamento(p)
        return _json({"pago": True, "token": p["token"], "valor": p["valor_centavos"], "destino": _destino(p)})
    return _json({"pago": False, "expirado": not _pix_valido(p, 0)})


def _destino(p, pos_compra=True):
    """Para onde o navegador vai depois de pagar (caminho relativo ao site).

    checkout.depoisDePagar (ex.: "/finalizar-inscricao/?id={id}") leva a pessoa para uma página da oferta
    (upsell, obrigado) em vez do acesso; {id} e {token} viram os do pedido. Só vale para o checkout:
    compras feitas na loja do app voltam para o app."""
    depois = str((config.OFERTA.get("checkout") or {}).get("depoisDePagar") or "")
    if pos_compra and depois.startswith("/") and not depois.startswith("//") and p.get("origem") != "app":
        return depois.replace("{id}", urllib.parse.quote(str(p["id"]))).replace(
            "{token}", urllib.parse.quote(str(p.get("token") or "")))
    u = urllib.parse.urlparse(_link_acesso(p))
    return u.path + (f"?{u.query}" if u.query else "")


def r_webhook(corpo):
    corr = ((corpo or {}).get("charge") or {}).get("correlationID")
    # Ignora cobranças de outras ofertas e confirma direto na Woovi antes de liberar.
    if corr and corr.startswith(config.SLUG + "-") and woovi.status_cobranca(corr) == "COMPLETED":
        confirmar_pagamento(corr)
    return 200, {"Content-Type": "text/plain"}, b""


def r_cron(cab):
    """Chamado pela Vercel (vercel.json > crons). Pega pagamentos que o webhook perdeu e refaz entregas que falharam."""
    if not config.CRON_SECRET:
        raise Erro("CRON_SECRET não configurado.", 503)
    if not hmac.compare_digest(str(cab.get("authorization") or ""), f"Bearer {config.CRON_SECRET}"):
        raise Erro("Não autorizado.", 401)
    agora = datetime.now(timezone.utc)
    iso = lambda d: d.isoformat()  # noqa: E731
    feito = {"confirmados": 0, "entregas": 0}

    for p in banco().listar({"status": "eq.aguardando_pagamento", "pix_expira_em": f"gt.{iso(agora - timedelta(minutes=30))}"}, 40):
        if _conferir_na_woovi(p)["status"] == "pago":
            feito["confirmados"] += 1

    for p in banco().listar({"status": "eq.pago", "pago_em": f"gt.{iso(agora - timedelta(hours=48))}"}, 60):
        if not all(p.get(f) for f in ("utmify_pago", "meta_enviado", "email_enviado", "parceiro_pago")):
            pos_pagamento(p)
            feito["entregas"] += 1
    return _json({"ok": True, **feito})


def r_dev_pagar(q):
    if not config.MODO_TESTE or config.NA_VERCEL:
        raise Erro("Não encontrado.", 404)
    p = _pedido(q.get("id", ""))
    p = confirmar_pagamento(p["correlation_id"])
    return _json({"pago": True, "token": p["token"], "valor": p["valor_centavos"], "destino": _destino(p)})


def _publico(it):
    ent = it.get("entrega") or {}
    return {"id": it["id"], "nome": it["nome"], "descricao": it.get("descricao", ""),
            "tipo": ent.get("tipo", "link"), "rotulo": ent.get("rotulo") or ("BAIXAR" if ent.get("tipo") == "arquivo" else "ACESSAR")}


_SEM_TABELA_ACESSOS = []


def registrar_acesso(tipo, ip, cab, pedido=None, cliente=None, detalhe=None):
    """Guarda quando o cliente abre o conteúdo (kit_acessos). É a principal prova numa MED do Pix.
    Nunca atrapalha a entrega: se a tabela ainda não existe no Supabase, só avisa uma vez no log."""
    if _SEM_TABELA_ACESSOS:
        return
    try:
        banco("kit_acessos").criar({
            "tipo": tipo, "detalhe": (str(detalhe)[:120] if detalhe else None),
            "pedido_id": (pedido or {}).get("id"), "cliente_id": (cliente or {}).get("id") or (pedido or {}).get("cliente_id"),
            "ip": ip, "user_agent": str((cab or {}).get("user-agent") or "")[:250] or None,
        })
    except Exception as e:  # noqa: BLE001
        if "kit_acessos" in str(e) and ("404" in str(e) or "PGRST205" in str(e) or "does not exist" in str(e)):
            _SEM_TABELA_ACESSOS.append(True)
            print("[acessos] tabela kit_acessos não existe: rode o supabase/kit_schema.sql atualizado")
        else:
            traceback.print_exc()


def r_acesso(token, ip=None, cab=None):
    p = _pedido_token(token)
    registrar_acesso("pagina_acesso", ip, cab, pedido=p)
    if config.APP_ATIVO:  # oferta com app: a página de acesso antiga só leva para o app
        return _json({"app": _destino(p, pos_compra=False)})
    itens = [_publico(config.item(i)) for i in p.get("itens") or [] if config.item(i)]
    return _json({"nome": p["nome"], "email": p.get("email") or "", "canal": config.CANAL, "itens": itens})


def r_acesso_item(token, id_, ip=None, cab=None):
    p = _pedido_token(token)
    if id_ not in (p.get("itens") or []) or not config.item(id_):
        raise Erro("Item não incluído no seu pedido.", 403)
    registrar_acesso("item", ip, cab, pedido=p, detalhe=id_)
    ent = config.item(id_).get("entrega") or {}
    if ent.get("tipo") == "arquivo":
        nome = os.path.basename(str(ent.get("arquivo") or ""))
        caminho = os.path.join(config.PASTA_ENTREGAS, nome)
        if not nome or not os.path.isfile(caminho):
            raise Erro("Arquivo indisponível. Fale com o suporte.", 404)
        with open(caminho, "rb") as f:
            dados = f.read()
        tipo = mimetypes.guess_type(nome)[0] or "application/octet-stream"
        return 200, {"Content-Type": tipo, "Content-Disposition": f'attachment; filename="{nome}"',
                     "Cache-Control": "private, no-store"}, dados
    # {token} no link vira o token deste pedido (ex.: login automático num app próprio da oferta)
    url = str(ent.get("url") or "").replace("{token}", urllib.parse.quote(str(p["token"])))
    if url.startswith("/") and not url.startswith("//"):
        url = config.SITE_URL + url
    if not url.startswith(("https://", "http://")):
        raise Erro("Link indisponível. Fale com o suporte.", 404)
    return 302, {"Location": url, "Cache-Control": "no-store"}, b""


# ---------- funil e extensão da oferta ----------

def r_lead(corpo, ip, cab=None):
    """O funil guarda o que a pessoa escolheu antes do checkout (ex.: nome e modelo do certificado).
    Devolve o id; o funil manda para /pagamento?id=<id>, que já abre preenchido."""
    nome = re.sub(r"\s+", " ", str(corpo.get("nome") or "")).strip()[:80]
    try:
        dados = extensao.chamar("dados_lead", corpo) if extensao.tem("dados_lead") else {}
    except ValueError as e:
        raise Erro(str(e))
    utm = {k: str(v)[:250] for k, v in (corpo.get("utm") or {}).items() if k in UTM_ACEITAS and v} \
        if isinstance(corpo.get("utm"), dict) else {}
    novo = {"nome": nome, "dados": dados or {}}
    if utm:
        novo["utm"] = utm
    if corpo.get("id"):
        try:
            uuid.UUID(str(corpo["id"]))
            p = banco().atualizar(str(corpo["id"]), novo, {"status": "neq.pago"})
            if p:
                # quem volta com o pedido salvo no navegador também é lead (o painel conta pessoas distintas)
                track.servidor("lead", cab, p)
                return _json({"id": p["id"]})
        except ValueError:
            pass
    v, s = track.ids(cab)
    p = banco().criar({**novo, "status": "lead", "itens": [], "ip": ip, "rastreio": {"v": v, "s": s}})
    track.servidor("lead", cab, p)
    return _json({"id": p["id"]})


class _KitExt:
    """O que o oferta_ext.py pode usar nas rotas /api/ext/...

    Uma instância por requisição: `cabecalhos` (nomes em minúsculas, ex.: cookie, authorization), `ip` e
    `corpo_bruto` (bytes, para multipart/form-data, que não vira o dict `corpo`)."""
    Erro = Erro
    json = staticmethod(_json)
    compras_de = staticmethod(membros.compras_de)

    def __init__(self, cabecalhos=None, ip=None, corpo_bruto=b""):
        self.cabecalhos = cabecalhos or {}
        self.ip = ip
        self.corpo_bruto = corpo_bruto or b""

    @staticmethod
    def pedido(id_):
        """Pedido pelo id (Erro 404 se não existir)."""
        return _pedido(id_)

    @staticmethod
    def novo_pedido(base, itens, origem="ext"):
        """Pedido avulso com os dados da pessoa de `base` (ex.: upsell depois da compra), já com o Pix gerado.
        Devolve {"id", "pago", "pix"} como POST /api/pix; acompanhe com GET /api/pix/status?id=."""
        itens = [i for i in dict.fromkeys(itens or []) if config.item(i)]
        if not itens:
            raise Erro("Produto indisponível.", 404)
        valor = sum(config.preco(i) for i in itens)
        p = banco().criar({
            "nome": base.get("nome") or "Cliente", "email": base.get("email"), "whatsapp": base.get("whatsapp"),
            "cpf": base.get("cpf"), "itens": itens, "valor_centavos": valor, "ip": base.get("ip"), "origem": origem,
            "cliente_id": base.get("cliente_id"), "utm": base.get("utm"), "rastreio": base.get("rastreio"),
        })
        p = _gerar_pix(p, itens, valor)
        return {"id": p["id"], "pago": False, "pix": _resumo_pix(p)}

    @staticmethod
    def pix_valido(p, folga_min=2):
        return _pix_valido(p, folga_min)

    @staticmethod
    def resumo_pix(p):
        return _resumo_pix(p)

    @staticmethod
    def cliente_app(q):
        return _cliente_app(q)

    @staticmethod
    def arquivo(dados, tipo, nome, inline=False):
        return 200, {"Content-Type": tipo, "Content-Disposition": f'{"inline" if inline else "attachment"}; filename="{nome}"',
                     "Cache-Control": "private, no-cache"}, dados

    @staticmethod
    def pedidos_pagos(cliente):
        return banco().listar({"cliente_id": f"eq.{cliente['id']}", "status": "eq.pago"}, 100, "pago_em.asc")

    @staticmethod
    def salvar_dados(p, novos, condicoes=None):
        return banco().atualizar(p["id"], {"dados": {**(p.get("dados") or {}), **novos}}, condicoes)


def r_ext(metodo, partes, q, corpo, cab=None, ip=None, bruto=b""):
    kit = _KitExt(cab, ip, bruto)
    resp = extensao.chamar("rota", metodo, partes, q, corpo, kit) if extensao.tem("rota") else None
    if resp is None:
        raise Erro("Não encontrado.", 404)
    return resp


# ---------- app de membros (/app) ----------

def _cliente_app(q):
    if not config.APP_ATIVO:
        raise Erro("Não encontrado.", 404)
    cliente = membros.cliente_por_ref(q.get("c"))
    if not cliente:
        raise Erro("Link inválido. Peça um novo na tela de entrada.", 403)
    return cliente


def r_app_acesso(q, ip=None, cab=None):
    cliente = _cliente_app(q)
    registrar_acesso("app", ip, cab, cliente=cliente)
    track.servidor("app", cab)
    compras = membros.compras_de(cliente)
    pendentes = banco().listar({"cliente_id": f"eq.{cliente['id']}", "origem": "eq.app",
                                "status": "eq.aguardando_pagamento"}, 20, "criado_em.desc")
    pix = [{"id": p["id"], "produto": (p.get("itens") or [""])[0], "pix": _resumo_pix(p)} for p in pendentes if _pix_valido(p)]
    visiveis = {k: v for k, v in compras.items() if not config.inclui(k)}  # pacote: só os itens dele aparecem
    return _json({"nome": cliente.get("nome") or "", "compras": visiveis, "loja": membros.a_venda(compras), "pixPendentes": pix,
                  "contato": "whatsapp" if config.CANAL == "whatsapp" else "email"})


def r_app_conteudo(q):
    cliente = _cliente_app(q)
    return _json({"produtos": membros.conteudo(cliente, membros.compras_de(cliente))})


def r_app_midia(q, ip=None, cab=None):
    cliente = _cliente_app(q)
    bloco = membros.bloco_midia(cliente, membros.compras_de(cliente), q.get("p"), q.get("d"), q.get("i"))
    if not bloco:
        raise Erro("Conteúdo não liberado.", 403)
    registrar_acesso("midia", ip, cab, cliente=cliente, detalhe="/".join(str(q.get(k) or "") for k in ("p", "d", "i")))
    if bloco.get("storage"):
        url = banco().url_assinada(str(bloco["storage"]).lstrip("/"))
        if not url:
            raise Erro("Arquivo indisponível. Fale com o suporte.", 404)
        return 302, {"Location": url, "Cache-Control": "private, no-store"}, b""
    caminho = membros.caminho_arquivo(bloco.get("arquivo"))
    if not caminho:
        raise Erro("Arquivo indisponível. Fale com o suporte.", 404)
    with open(caminho, "rb") as f:
        dados = f.read()
    nome = os.path.basename(caminho)
    cab = {"Content-Type": mimetypes.guess_type(nome)[0] or "application/octet-stream", "Cache-Control": "private, max-age=3600"}
    if bloco.get("tipo") == "arquivo":
        cab["Content-Disposition"] = f'attachment; filename="{nome}"'
    return 200, cab, dados


def r_app_link(corpo):
    """'Esqueci o link': manda o link do app pelo canal da oferta. Sempre responde igual (não revela quem comprou)."""
    if not config.APP_ATIVO:
        raise Erro("Não encontrado.", 404)
    bruto = str(corpo.get("contato") or "").strip().lower()
    contato = telefone(bruto) if config.CANAL == "whatsapp" else (bruto if EMAIL_RE.match(bruto) else None)
    if not contato:
        raise Erro("Digite seu WhatsApp com DDD." if config.CANAL == "whatsapp" else "Digite um e-mail válido.")
    cliente = banco("kit_clientes").obter("contato", contato)
    if cliente and membros.pode_enviar_link(cliente):
        link = membros.link_app(cliente)
        try:
            if config.CANAL == "whatsapp":
                parceiro.reenvio_acesso(cliente, link)
            elif cliente.get("email") and config.EMAIL_ATIVO:
                envio.enviar(cliente["email"], f"Seu link de acesso: {config.APP.get('nome') or config.OFERTA['nome']}",
                             envio.html_acesso(cliente.get("nome") or "", link, [], selo="SEU LINK DE ACESSO",
                                               mensagem="Aqui está o seu link de acesso. Ele é só seu: guarde este e-mail."))
        except Exception:  # noqa: BLE001
            traceback.print_exc()
    return _json({"ok": True})


def r_app_pix(corpo, ip, cab):
    """Compra dentro do app (loja): Pix na hora, com os dados que a pessoa já deu no checkout."""
    cliente = _cliente_app(corpo)
    produto = str(corpo.get("produto") or "")
    compras = membros.compras_de(cliente)
    if produto in compras:
        return _json({"pago": True})
    if produto not in membros.a_venda(compras):
        raise Erro("Produto indisponível.", 404)
    for p in banco().listar({"cliente_id": f"eq.{cliente['id']}", "origem": "eq.app",
                             "status": "eq.aguardando_pagamento"}, 20, "criado_em.desc"):
        if p.get("itens") == [produto] and _pix_valido(p, 5):
            return _json({"id": p["id"], "pago": False, "pix": _resumo_pix(p)})
    valor = int(config.item(produto)["preco"])
    m = corpo.get("meta") if isinstance(corpo.get("meta"), dict) else {}
    p = banco().criar({
        "nome": cliente.get("nome") or "Cliente", "email": cliente.get("email"), "whatsapp": cliente.get("whatsapp"),
        "itens": [produto], "valor_centavos": valor, "ip": ip, "origem": "app", "cliente_id": cliente["id"],
        "rastreio": {"fbp": m.get("fbp") if re.fullmatch(r"fb\.\d\.\d+\.\d+", str(m.get("fbp") or "")) else None,
                     "fbc": None, "ua": str(cab.get("user-agent") or "")[:250] or None, "url": f"{config.SITE_URL}/app/",
                     "v": track.ids(cab)[0], "s": track.ids(cab)[1]},
    })
    p = _gerar_pix(p, [produto], valor)
    track.servidor("pix_gerado", cab, p, valor=valor, dados={"origem": "app", "itens": produto})
    return _json({"id": p["id"], "pago": False, "pix": _resumo_pix(p)})


def r_app_pix_status(q):
    cliente = _cliente_app(q)
    p = _pedido(q.get("id", ""))
    if p.get("cliente_id") != cliente["id"]:
        raise Erro("Pedido não encontrado.", 404)
    p = _conferir_na_woovi(p)
    if p["status"] == "pago":
        pos_pagamento(p)
        return _json({"pago": True, "produto": (p.get("itens") or [""])[0], "valor": p["valor_centavos"]})
    return _json({"pago": False, "expirado": not _pix_valido(p, 0)})


def r_app_manifest(q):
    a = config.APP
    ref = q.get("c") if membros.REF_RE.fullmatch(str(q.get("c") or "")) else ""
    icone = a.get("icone") or a.get("logo") or "/favicon.png"
    corpo = {"name": a.get("nome") or config.OFERTA["nome"], "short_name": (a.get("nome") or config.OFERTA["nome"])[:12],
             "start_url": f"/app/?c={ref}" if ref else "/app/", "scope": "/app/", "display": "standalone",
             "background_color": (a.get("tema") or {}).get("fundo", "#f0f2f5"),
             "theme_color": (a.get("tema") or {}).get("cartao", "#ffffff"),
             "icons": [{"src": icone, "sizes": "192x192 512x512", "purpose": "any"}]}
    return 200, {"Content-Type": "application/manifest+json; charset=utf-8", "Cache-Control": "no-store"}, \
        json.dumps(corpo, ensure_ascii=False).encode()


def r_saude():
    falta = config.falta_configurar()
    return _json({"ok": not falta, "oferta": config.SLUG, "faltaConfigurar": falta, "modoTeste": config.MODO_TESTE,
                  "siteUrl": config.SITE_URL})


def tratar(metodo, caminho, query_str, corpo_bytes, cabecalhos=None):
    try:
        q = {k: v[0] for k, v in urllib.parse.parse_qs(query_str or "").items()}
        rota = q.pop("__rota", None)
        partes = [x for x in (rota if rota is not None else caminho.split("/api/", 1)[-1]).split("/") if x]
        corpo = {}
        cab = {k.lower(): v for k, v in (cabecalhos or {}).items()}
        multipart = "multipart/form-data" in str(cab.get("content-type") or "")
        if metodo in ("POST", "PUT", "PATCH", "DELETE") and corpo_bytes and not multipart:
            try:
                limite = 4_000_000 if partes[:1] == ["ext"] else 200_000  # extensão pode receber foto
                corpo = json.loads(corpo_bytes[:limite].decode("utf-8"))
            except ValueError:
                corpo = {}
            if not isinstance(corpo, dict):
                corpo = {}
        ip = (cab.get("x-forwarded-for") or cab.get("x-real-ip") or "").split(",")[0].strip()[:45] or None

        if partes == ["pix"] and metodo == "POST":
            return r_pix(corpo, ip, cab)
        if partes == ["pix", "status"]:
            return r_status(q)
        if partes == ["pedido"]:
            return r_pedido(q)
        if partes == ["woovi", "webhook"]:
            return r_webhook(corpo) if metodo == "POST" else (200, {"Content-Type": "text/plain"}, b"")
        if partes == ["cron", "recuperacao"]:
            return r_cron(cab)
        if partes == ["dev", "pagar"] and metodo == "POST":
            return r_dev_pagar(q)
        if partes == ["saude"]:
            return r_saude()
        if partes == ["t"] and metodo == "POST":  # etapas do funil vistas no navegador (kit_eventos)
            track.r_track(corpo, cab)
            return 204, {"Cache-Control": "no-store"}, b""
        if partes == ["lead"] and metodo == "POST":
            return r_lead(corpo, ip, cab)
        if partes[:1] == ["ext"]:
            return r_ext(metodo, partes[1:], q, corpo, cab, ip, corpo_bytes if partes[:1] == ["ext"] else b"")
        if partes[:1] == ["app"]:
            rotas = {("GET", "acesso"): lambda: r_app_acesso(q, ip, cab), ("GET", "conteudo"): lambda: r_app_conteudo(q),
                     ("GET", "midia"): lambda: r_app_midia(q, ip, cab), ("POST", "link"): lambda: r_app_link(corpo),
                     ("POST", "pix"): lambda: r_app_pix(corpo, ip, cab), ("GET", "pix/status"): lambda: r_app_pix_status(q),
                     ("GET", "manifest"): lambda: r_app_manifest(q)}
            rota_app = rotas.get((metodo, "/".join(partes[1:])))
            if rota_app:
                return rota_app()
        if len(partes) == 2 and partes[0] == "acesso":
            return r_acesso(partes[1], ip, cab)
        if len(partes) == 4 and partes[0] == "acesso" and partes[2] == "item":
            return r_acesso_item(partes[1], partes[3], ip, cab)
        raise Erro("Não encontrado.", 404)
    except Erro as e:
        return _json({"erro": str(e)}, e.status)
    except config.ConfigFaltando as e:
        print(f"[config] {e}")
        return _json({"erro": "O site está em manutenção rápida. Tente de novo em alguns minutos."}, 503)
    except Exception:
        traceback.print_exc()
        return _json({"erro": "Erro interno. Tente de novo."}, 500)
