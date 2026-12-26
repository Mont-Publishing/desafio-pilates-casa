"""Monta o funil (quiz e bio) a partir das etapas capturadas do Inlead.

Entrada (nesta pasta):
  funil_quiz.json, funil_bio.json   conteúdo original (descriptografado do Inlead)
  captura/quiz, captura/bio         HTML de cada etapa como o Inlead monta no celular (+ head.html)
Saída:
  site/quiz/index.html, site/bio/index.html e as imagens em site/funil/img/

Uso:  python3 ferramentas/funil/montar_funil.py      (rode de novo se mudar algo aqui)
      depois rode `python3 kit.py atualizar` no kit-ofertas, que põe os scripts do kit nas páginas
"""
import glob
import html
import json
import os
import re
import urllib.request

AQUI = os.path.dirname(os.path.abspath(__file__))
RAIZ = os.path.dirname(os.path.dirname(AQUI))
SITE = os.path.join(RAIZ, "site")
IMG = os.path.join(SITE, "funil", "img")
CHECKOUT = "/pagamento"  # o kit troca o checkout da OnProfit por /pagamento (Pix Woovi)
# VSL do quiz no vturb novo (conta e player). O player do Inlead original é trocado por este.
VSL_CONTA = "b255b074-c512-4e9a-b6ed-8074817c0fe3"
VSL_PLAYER = "6b2f5d5886933e2728dc01a0"
VSL_VIDEO = "6b2f5d4eb2d5abf18dcdbc76"  # usado só no preload do main.m3u8

FUNIS = {
    # nome: (json, pasta capturada, saída, título, redireciona desktop para)
    "quiz": ("funil_quiz.json", "captura/quiz", "quiz/index.html", "/bio"),
    "bio": ("funil_bio.json", "captura/bio", "bio/index.html", None),
}


def baixar(url):
    nome = os.path.basename(url.split("?")[0])
    destino = os.path.join(IMG, nome)
    if not os.path.exists(destino):
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0", "Referer": "https://pilates.laystrancoso.com/"})
        with urllib.request.urlopen(req, timeout=60) as r:
            open(destino, "wb").write(r.read())
    return "/funil/img/" + nome


def imagens_locais(texto):
    return re.sub(r"https://media\.inlead\.cloud/uploads/[^\"'\s)&]+", lambda m: baixar(m.group(0)), texto)


def estilos(head):
    saida = []
    for m in re.finditer(r"<style([^>]*)>(.*?)</style>", head, re.S):
        attrs, css = m.groups()
        if "vturb" in attrs or "data-n-href" in attrs:  # vturb põe o dele; o dd39... já está no inlead.css
            continue
        saida.append(f"<style{attrs}>{css}</style>")
    return "\n".join(saida)


def limpar_etapa(h):
    # loading capturado no meio da animação: volta para 0%
    h = re.sub(r'(<div class="w-\[2rem\] flex justify-end">)\d+%(</div>)', r"\g<1>0%\2", h)
    h = re.sub(r'(class="progress min-w-\[1px\]" style="height: 12px; width: )[\d.]+%', r"\g<1>0%", h)
    # vídeo: volta ao embed original (o onload do vturb monta a URL com as UTMs da página)
    # vídeo: troca o iframe do vturb original pelo player novo; o script dele só carrega quando a etapa abre
    js = (f"var s=document.createElement('script');s.src='https://scripts.converteai.net/{VSL_CONTA}/players/"
          f"{VSL_PLAYER}/v4/player.js';s.async=!0;document.head.appendChild(s);")
    novo = (f'<vturb-smartplayer id="vid-{VSL_PLAYER}" data-onload="{js}" style="display: block; margin: 0 auto; '
            f'width: 100%; max-width: 400px;"><div class="vturb-player-placeholder" style="position: relative; '
            f'width: 100%; padding: 178.21782178217822% 0 0; z-index: 0; background-color: black;"></div></vturb-smartplayer>')
    h = re.sub(r'<div id="ifr_[0-9a-f]+_wrapper".*?</iframe>\s*</div>\s*</div>', novo, h, flags=re.S)
    # swiper capturado já deslocado: o funil.js posiciona
    h = re.sub(r'(class="swiper-wrapper" style="[^"]*?)transform: translate3d\([^)]*\);', r"\1", h)
    return h


def config_funil(funil):
    """Só o que o funil.js precisa: ordem das etapas, destino de cada opção/botão, loadings e revelações."""
    nav = funil.get("navigation") or {}
    etapas = []
    for s in funil["steps"]:
        e = {"id": s["id"], "opcoes": [], "botoes": [], "loadings": [], "revelar": []}
        for l in s["layers"]:
            c, t = l["content"], l["type"]
            if t == "options":
                e["opcoes"].append({
                    "el": c["name"], "obrigatorio": bool(c.get("required")),
                    "multipla": bool(c.get("multiple")) or bool(c.get("awaitSubmit")),
                    "destinos": [o.get("destination") or nav.get(o["id"]) or "next" for o in c["options"]],
                    "valores": [re.sub(r"<[^>]+>", "", html.unescape(o.get("label") or "")).replace("\xa0", " ").strip()
                                for o in c["options"]],
                })
            elif t == "button":
                dest = c.get("destination") or "next"
                if c.get("type") == "redirect" and "onprofit" in dest:
                    dest = CHECKOUT
                e["botoes"].append({"el": c["name"], "tipo": c.get("type") or "next", "destino": dest})
            elif t == "loading":
                e["loadings"].append({"el": c["name"], "segundos": c.get("seconds") or 3, "inicio": c.get("starts") or 0,
                                      "destino": c.get("destination") or "next"})
            starts = (l.get("effects") or {}).get("starts")
            if starts:
                e["revelar"].append({"el": c["name"], "segundos": starts})
        etapas.append(e)
    return {"etapas": etapas}


def montar(nome, arq_json, pasta_cap, saida, desktop_para):
    funil = json.load(open(os.path.join(AQUI, arq_json), encoding="utf-8"))
    cap = os.path.join(AQUI, pasta_cap)
    head = open(os.path.join(cap, "head.html"), encoding="utf-8").read()
    ordem = json.load(open(os.path.join(cap, "ordem.json")))
    arquivos = {os.path.basename(f).split("_", 1)[1][:-5]: f for f in glob.glob(os.path.join(cap, "[0-9]*_step_*.html"))}
    faltam = [s["id"] for s in funil["steps"] if "step_" + s["id"] not in arquivos]
    if faltam:
        raise SystemExit(f"{nome}: etapas sem captura: {faltam}")
    partes = []
    for i, s in enumerate(funil["steps"]):
        h = limpar_etapa(open(arquivos["step_" + s["id"]], encoding="utf-8").read())
        if i:
            h = h.replace('class="main-content ', 'hidden class="main-content ', 1)
        partes.append(h)
    d = funil["design"]
    titulo = html.escape(funil["title"])
    cfg = config_funil(funil)
    cfg["desktopPara"] = desktop_para
    pagina = f"""<!DOCTYPE html>
<html lang="pt-BR">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0, maximum-scale=1.0, user-scalable=no">
<meta http-equiv="content-language" content="pt-BR">
<title>{titulo}</title>
<meta property="og:title" content="{titulo}">
<meta property="og:locale" content="pt_BR">
<meta property="og:type" content="website">
<meta name="theme-color" content="{d['backgroundColor']}">
<meta name="msapplication-navbutton-color" content="{d['backgroundColor']}">
<meta name="apple-mobile-web-app-status-bar-style" content="{d['backgroundColor']}">
<link rel="preload" href="/funil/fontes/586e57b3d60ee73a-s.p.woff2" as="font" type="font/woff2" crossorigin="anonymous">
<link rel="stylesheet" href="/funil/inlead.css">
{estilos(head)}
<style>[hidden].main-content{{display:none!important}}.swiper{{touch-action:pan-y}}.swiper-wrapper{{display:flex;transition-property:transform}}</style>
</head>
<body class="group/body">
<div id="__next"><main class=""><div class="ease opacity-100"><div class="ease opacity-100">
{chr(10).join(partes)}
</div></div></main></div>
<script>window.FUNIL={json.dumps(cfg, ensure_ascii=False)};</script>
<script src="/funil/funil.js"></script>
</body>
</html>
"""
    if f"vid-{VSL_PLAYER}" in pagina:  # pré-carregamento que o vturb manda colocar no <head>
        pagina = pagina.replace("</head>", (
            '<script>!function(i,n){i._plt=i._plt||(n&&n.timeOrigin?n.timeOrigin+n.now():Date.now())}(window,performance);</script>\n'
            f'<link rel="preload" href="https://scripts.converteai.net/{VSL_CONTA}/players/{VSL_PLAYER}/v4/player.js" as="script">\n'
            '<link rel="preload" href="https://scripts.converteai.net/lib/js/smartplayer-wc/v4/smartplayer.js" as="script">\n'
            f'<link rel="preload" href="https://cdn.converteai.net/{VSL_CONTA}/{VSL_VIDEO}/main.m3u8" as="fetch">\n'
            '<link rel="dns-prefetch" href="https://cdn.converteai.net">\n<link rel="dns-prefetch" href="https://scripts.converteai.net">\n'
            '<link rel="dns-prefetch" href="https://images.converteai.net">\n<link rel="dns-prefetch" href="https://license.vturb.com">\n</head>'), 1)
    pagina = imagens_locais(pagina)
    pagina = re.sub(r"https://pay\.onprofit\.com\.br/[^\"'\s<>]*", CHECKOUT, pagina)  # checkout da OnProfit -> Pix do kit
    destino = os.path.join(SITE, saida)
    os.makedirs(os.path.dirname(destino), exist_ok=True)
    open(destino, "w", encoding="utf-8").write(pagina)
    print(f"{nome}: {len(funil['steps'])} etapas -> site/{saida} ({len(pagina) // 1024} KB)")
    return ordem


if __name__ == "__main__":
    os.makedirs(IMG, exist_ok=True)
    for nome, args in FUNIS.items():
        montar(nome, *args)
    print("imagens:", len(os.listdir(IMG)))
