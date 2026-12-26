"""Lista única das variáveis de ambiente do kit: usada pelo /api/saude e pelo `kit.py envs`.

Cada variável diz para que serve, onde pegar o valor e se é a mesma em todas as ofertas.
`quando(oferta)` decide se ela é obrigatória para esta oferta (depende do oferta.json).
"""


def _pede(oferta, campo, padrao):
    return (oferta.get("checkout") or {}).get(campo, padrao)


def canal(o):
    """Por onde o cliente recebe o link de acesso: 'email' (Resend) ou 'whatsapp' (o parceiro manda)."""
    return "whatsapp" if str(o.get("canalAcesso") or "email").lower() == "whatsapp" else "email"


def usa_email(o):
    """Oferta por e-mail que manda o link pelo Resend. "email": {"ativo": false} desliga o envio (e a exigência do Resend)."""
    return canal(o) == "email" and (o.get("email") or {}).get("ativo", True) is not False


def entrega_parceiro(o):
    return canal(o) == "whatsapp"


def pede_whatsapp(o):
    return entrega_parceiro(o) or _pede(o, "pedirWhatsapp", "opcional") != "nao"


def parceiro_obrigatorio(o):
    """URLs do parceiro exigidas (e Pix bloqueado sem elas). "parceiro": {"obrigatorio": false} deixa opcionais:
    útil com o app ligado, em que a pessoa entra no app logo depois de pagar."""
    return pede_whatsapp(o) and (o.get("parceiro") or {}).get("obrigatorio", True) is not False


def usa_meta(o):
    return bool([p for p in (o.get("meta") or {}).get("pixels", []) if p])


SEMPRE = lambda o: True  # noqa: E731
NUNCA = lambda o: False  # noqa: E731

# (nome, grupo, obrigatória quando, igual em todas as ofertas?, onde pegar, exemplo)
VARIAVEIS = [
    ("SITE_URL", "Site", SEMPRE, False,
     "Endereço final da oferta, sem barra no fim. Vai nos links de acesso do e-mail/WhatsApp.",
     "https://minhaoferta.com.br"),

    ("SUPABASE_URL", "Supabase", SEMPRE, False,
     "Projeto do Supabase DESTA oferta (um por oferta) > Project Settings > API > Project URL.", "https://abcdefgh.supabase.co"),
    ("SUPABASE_SERVICE_ROLE_KEY", "Supabase", SEMPRE, False,
     "Supabase > projeto da oferta > Project Settings > API Keys > Secret keys > default (sb_secret_...). Secreta: nunca no front.", ""),

    ("WOOVI_APP_ID", "Woovi", SEMPRE, True,
     "Woovi > API/Plugins > Nova API > copiar o AppID (o valor inteiro, sem 'Bearer').", ""),
    ("WOOVI_API_URL", "Woovi", NUNCA, True,
     "Só mude para testar na sandbox: https://api.woovi-sandbox.com", "https://api.woovi.com"),
    ("PIX_EXPIRA_SEGUNDOS", "Woovi", NUNCA, False,
     "Validade do Pix em segundos (padrão 3600 = 1 hora; o retrato-amor usa 900 = 15 min).", "3600"),

    ("RESEND_API_KEY", "E-mail", usa_email, True,
     "Resend > API Keys > Create API Key (com o domínio do remetente verificado em Domains).", ""),
    ("EMAIL_REMETENTE", "E-mail", usa_email, False,
     "Nome e e-mail que aparecem como remetente; o domínio precisa estar verificado no Resend.",
     "Nome da Oferta <acesso@minhaoferta.com.br>"),
    ("EMAIL_SUPORTE", "E-mail", NUNCA, False,
     "E-mail que recebe as respostas dos clientes (padrão: 'suporte' do oferta.json).", ""),

    ("UTMIFY_API_TOKEN", "Utmify", SEMPRE, True,
     "Utmify > Integrações > Webhooks > Credenciais de API > Adicionar credencial.", ""),
    ("UTMIFY_TEST", "Utmify", NUNCA, False,
     "Coloque 1 só para testar: as vendas chegam na Utmify marcadas como teste.", ""),

    ("META_CAPI_TOKEN", "Meta", usa_meta, False,
     "Gerenciador de Eventos > pixel 1 do oferta.json > Configurações > API de Conversões > Gerar token.", ""),
    ("META_CAPI_TOKEN_2", "Meta", NUNCA, False,
     "Mesmo caminho, para o 2º pixel de meta.pixels (se ele estiver em outra BM).", ""),
    ("META_TEST_EVENT_CODE", "Meta", NUNCA, False,
     "Só para testar: código da aba 'Testar eventos' (ex.: TEST12345). Apague depois.", ""),

    ("WEBHOOK_PIX_GERADO", "Parceiro (WhatsApp)", parceiro_obrigatorio, True,
     "URL que o parceiro de recuperação passou para receber cada Pix gerado (nome, telefone, código e link de pagamento).", ""),
    ("WEBHOOK_COMPRA_APROVADA", "Parceiro (WhatsApp)", parceiro_obrigatorio, True,
     "URL do parceiro para cada compra aprovada (leva o link de acesso: é por ela que a entrega por WhatsApp acontece).", ""),

    ("CRON_SECRET", "Vercel", SEMPRE, False,
     "Qualquer senha longa (gere com `openssl rand -hex 24`). A Vercel usa para chamar a rotina que confere pagamentos e refaz entregas que falharam.", ""),
]

# Nunca vão para a Vercel.
SO_NO_COMPUTADOR = {"MODO_TESTE"}


def avaliar(oferta, ambiente):
    """[(nome, grupo, obrigatoria, preenchida, igual_em_todas, ajuda, exemplo)] para esta oferta."""
    saida = []
    for nome, grupo, quando, igual, ajuda, exemplo in VARIAVEIS:
        saida.append((nome, grupo, bool(quando(oferta)), bool((ambiente.get(nome) or "").strip()), igual, ajuda, exemplo))
    return saida


def faltando(oferta, ambiente):
    return [nome for nome, _, obrig, ok, *_ in avaliar(oferta, ambiente) if obrig and not ok]
