"""Clona as páginas WordPress/Elementor do pós-compra (upsell e obrigado) para HTML estático.

Entrada:  ferramentas/wp/captura/*.html  (HTML original de laystrancoso.com)
Saída:    site/finalizar-inscricao/index.html, site/obrigado/index.html e os arquivos em site/wp/

- Baixa só o que a página usa do próprio site (CSS e, dentro deles, fontes e imagens).
- Tira o JS do WordPress (Elementor, jQuery, emoji, Doppus); ficam o player vturb, a revelação dos
  botões aos 110 s e o carregamento das imagens de fundo.
- "COMPRAR CARDÁPIO" passa a gerar o Pix do cardápio na própria página (site/wp/upsell.js).
- "NÃO COMPRAR CARDÁPIO" vai para /obrigado/.

Uso:  python3 ferramentas/wp/clonar_wp.py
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
