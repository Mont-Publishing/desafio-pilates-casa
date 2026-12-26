"""Clona as páginas WordPress/Elementor do pós-compra (upsell e obrigado) para HTML estático.

Entrada:  ferramentas/wp/captura/*.html  (HTML original de laystrancoso.com)
Saída:    site/finalizar-inscricao/index.html, site/obrigado/index.html e os arquivos em site/wp/

- Baixa só o que a página usa do próprio site (CSS e, dentro deles, fontes e imagens).
- Tira o JS do WordPress (Elementor, jQuery, emoji, Doppus); ficam o player vturb, a revelação dos
  botões aos 110 s e o carregamento das imagens de fundo.
- "COMPRAR CARDÁPIO" passa a gerar o Pix do cardápio na própria página (site/wp/upsell.js).
- "NÃO COMPRAR CARDÁPIO" vai para /obrigado/.

Uso:  python3 ferramentas/wp/clonar_wp.py   (depois: `python3 kit.py atualizar` no kit-ofertas)
"""
import os
import re
import urllib.parse
import urllib.request

AQUI = os.path.dirname(os.path.abspath(__file__))
SITE = os.path.join(os.path.dirname(os.path.dirname(AQUI)), "site")
HOST = "https://laystrancoso.com"

PAGINAS = {
    "finalizar-inscricao-desafio-2p.html": "finalizar-inscricao/index.html",
    "obrigado.html": "obrigado/index.html",
}
# VSL do upsell no vturb novo: troca conta e player do original
VSL_CONTA_ANTIGA, VSL_PLAYER_ANTIGO = "3b97e218-32f3-4b4e-bd42-156bc5536a12", "69fcea5f8b675ed05591c974"
VSL_CONTA, VSL_PLAYER, VSL_VIDEO = "b255b074-c512-4e9a-b6ed-8074817c0fe3", "6b2f53019b2c00fe6917fd65", "6b2f52fe86933e2728dbff24"
LINKS = {
    "https://pay.onprofit.com.br/mSIupwXn?off=eguiJ0": "#comprar-cardapio",  # upsell (versão Pix)
    "https://laystrancoso.com/obrigado": "/obrigado/",
}


def baixar(url):
    """Baixa um arquivo do site original para site/wp/<caminho> e devolve o caminho local."""
    u = urllib.parse.urlparse(url)
    caminho = "/wp" + urllib.parse.unquote(u.path)
    destino = os.path.join(SITE, caminho.lstrip("/"))
    if not os.path.exists(destino):
        os.makedirs(os.path.dirname(destino), exist_ok=True)
        req = urllib.request.Request(f"{u.scheme}://{u.netloc}{u.path}" + (f"?{u.query}" if u.query else ""),
                                     headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=60) as r:
            dados = r.read()
        if destino.endswith(".css"):
            dados = css_local(dados.decode("utf-8", "replace"), url).encode("utf-8")
        open(destino, "wb").write(dados)
    return caminho


def css_local(css, base):
    def troca(m):
        bruto = m.group(1).strip("'\" ")
        if bruto.startswith(("data:", "#")):
            return m.group(0)
        absoluto = urllib.parse.urljoin(base, bruto)
        if not absoluto.startswith(HOST):
            return m.group(0)
        try:
            return f'url("{baixar(absoluto)}")'
        except Exception as e:  # noqa: BLE001
            print("  ! não baixou", absoluto, e)
            return m.group(0)
    return re.sub(r"url\(([^)]+)\)", troca, css)


def email_cf(cod):
    """Desfaz a proteção de e-mail do Cloudflare (data-cfemail)."""
    k = int(cod[:2], 16)
    return "".join(chr(int(cod[i:i + 2], 16) ^ k) for i in range(2, len(cod), 2))


def manter_script(s):
    return ("converteai.net" in s or "displayHiddenElements" in s or "lazyloadRunObserver" in s) and "urlUpdater" not in s


def clonar(entrada, saida):
    h = open(os.path.join(AQUI, "captura", entrada), encoding="utf-8").read()
    # scripts: fica só o que a página precisa
    h = re.sub(r"<script\b[^>]*>.*?</script>\s*", lambda m: m.group(0) if manter_script(m.group(0)) else "", h, flags=re.S)
    # links de WordPress que não servem fora dele
    h = re.sub(r"<link\b[^>]*rel=['\"](?:alternate|EditURI|canonical|shortlink|https://api\.w\.org/|dns-prefetch)['\"][^>]*>\s*", "", h)
    h = re.sub(r"<meta name=['\"]generator['\"][^>]*>\s*", "", h)
    # CSS e imagens do próprio site
    h = re.sub(r"(href|src)=(['\"])(https://laystrancoso\.com/wp-(?:content|includes)/[^'\"]+)\2",
               lambda m: f"{m.group(1)}={m.group(2)}{baixar(m.group(3).replace('&#038;', '&'))}{m.group(2)}", h)
    h = re.sub(r"srcset=(['\"])([^'\"]+)\1", lambda m: "srcset=%s%s%s" % (m.group(1), ", ".join(
        (baixar(p.split()[0]) + " " + " ".join(p.split()[1:])).strip() if p.split()[0].startswith(HOST) else p
        for p in m.group(2).split(", ")), m.group(1)), h)
    # e-mail protegido pelo Cloudflare
    h = re.sub(r'<a href="/cdn-cgi/l/email-protection" class="__cf_email__" data-cfemail="([0-9a-f]+)">[^<]*</a>',
               lambda m: f'<a href="mailto:{email_cf(m.group(1))}">{email_cf(m.group(1))}</a>', h)
    if VSL_PLAYER_ANTIGO in h:
        h = h.replace(VSL_CONTA_ANTIGA, VSL_CONTA).replace(VSL_PLAYER_ANTIGO, VSL_PLAYER)
        h = h.replace(f'<vturb-smartplayer id="vid-{VSL_PLAYER}" style="display: block; margin: 0 auto; width: 100%; max-width: 400px;"></vturb-smartplayer>',
                      f'<vturb-smartplayer id="vid-{VSL_PLAYER}" style="display: block; margin: 0 auto; width: 100%; max-width: 400px;">'
                      '<div class="vturb-player-placeholder" style="position: relative; width: 100%; padding: 178.21782178217822% 0 0; '
                      'z-index: 0; background-color: black;"></div></vturb-smartplayer>')
        h = h.replace("</head>", (
            '<script>!function(i,n){i._plt=i._plt||(n&&n.timeOrigin?n.timeOrigin+n.now():Date.now())}(window,performance);</script>\n'
            f'<link rel="preload" href="https://scripts.converteai.net/{VSL_CONTA}/players/{VSL_PLAYER}/v4/player.js" as="script">\n'
            '<link rel="preload" href="https://scripts.converteai.net/lib/js/smartplayer-wc/v4/smartplayer.js" as="script">\n'
            f'<link rel="preload" href="https://cdn.converteai.net/{VSL_CONTA}/{VSL_VIDEO}/main.m3u8" as="fetch">\n'
            '<link rel="dns-prefetch" href="https://cdn.converteai.net">\n<link rel="dns-prefetch" href="https://scripts.converteai.net">\n'
            '<link rel="dns-prefetch" href="https://images.converteai.net">\n<link rel="dns-prefetch" href="https://license.vturb.com">\n</head>'), 1)
    for de, para in LINKS.items():
        h = h.replace(f'href="{de}"', f'href="{para}"')
    if "#comprar-cardapio" in h:
        h = h.replace("</body>", '<script src="/wp/upsell.js"></script>\n</body>', 1)
    # barra de progresso do Elementor (o JS dele preenchia ao aparecer na tela)
    h = re.sub(r'<div class="elementor-progress-bar" data-max="(\d+)">',
               r'<div class="elementor-progress-bar" data-max="\1" style="width:\1%">', h)
    destino = os.path.join(SITE, saida)
    os.makedirs(os.path.dirname(destino), exist_ok=True)
    open(destino, "w", encoding="utf-8").write(h)
    restos = sorted(set(re.findall(r"https?://laystrancoso\.com[^\s\"'<)]*", h)))
    print(f"{entrada} -> site/{saida}" + (f"\n  ainda aponta para o site original: {restos}" if restos else ""))


if __name__ == "__main__":
    for e, s in PAGINAS.items():
        clonar(e, s)
