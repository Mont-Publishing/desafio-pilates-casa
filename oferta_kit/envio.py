"""E-mail de acesso pelo Resend. Sem RESEND_API_KEY (só no computador), salva em .dados/emails."""
import html
import os
import time

from . import config
from .http import requisitar


def enviar(para, assunto, corpo_html):
    config.exigir("Resend (RESEND_API_KEY)", bool(config.RESEND_API_KEY))
    if not config.RESEND_API_KEY:
        pasta = os.path.join(config.PASTA_DADOS, "emails")
        os.makedirs(pasta, exist_ok=True)
        with open(os.path.join(pasta, f"{int(time.time()*1000)}-{para.replace('@', '_at_')}.html"), "w", encoding="utf-8") as f:
            f.write(f"<!-- Para: {html.escape(para)} | Assunto: {html.escape(assunto)} -->\n{corpo_html}")
        return True
    corpo = {"from": config.EMAIL_REMETENTE, "to": [para], "subject": assunto, "html": corpo_html}
    if config.EMAIL_SUPORTE:
        corpo["reply_to"] = config.EMAIL_SUPORTE
    st, resp = requisitar("POST", "https://api.resend.com/emails",
                          {"Authorization": f"Bearer {config.RESEND_API_KEY}"}, corpo, timeout=30)
    if st >= 300:
        raise RuntimeError(f"Resend {st}: {resp}")
    return True


def html_acesso(nome, link, itens, mensagem=None, selo="PAGAMENTO CONFIRMADO ✓", botao=None):
    o = config.OFERTA
    tema = o.get("tema", {})
    fundo, destaque, texto = tema.get("fundo", "#1a1a1a"), tema.get("destaque", "#f5c542"), tema.get("texto", "#ffffff")
    msg = mensagem or o.get("email", {}).get("mensagem", "Seu pagamento foi confirmado. Clique no botão abaixo para acessar o que você comprou.")
    botao = botao or ("ABRIR MEU APLICATIVO →" if config.APP_ATIVO else "ACESSAR MINHA COMPRA →")
    lista = "".join(f"<li style='margin:4px 0'>{html.escape(i['nome'])}</li>" for i in itens)
    suporte = (f"<p style='margin:20px 0 0;font-size:13px;opacity:.85'>Dúvidas? Responda este e-mail ou escreva para "
               f"<a href='mailto:{html.escape(config.EMAIL_SUPORTE)}' style='color:{destaque}'>{html.escape(config.EMAIL_SUPORTE)}</a>.</p>"
               if config.EMAIL_SUPORTE else "")
    return f"""<!doctype html><html><body style="margin:0;background:{fundo};font-family:Arial,sans-serif;color:{texto}">
<div style="max-width:560px;margin:0 auto;padding:32px 20px;text-align:center">
  <h1 style="margin:0 0 8px;font-size:26px">{html.escape(o['nome'])}</h1>
  <p style="display:inline-block;margin:6px 0 18px;padding:6px 14px;border:1px solid {destaque};border-radius:99px;color:{destaque};font-size:12px;font-weight:800;letter-spacing:2px">{html.escape(selo)}</p>
  <h2 style="margin:0 0 12px;font-size:21px">Olá, {html.escape(nome.split(' ')[0])}!</h2>
  <p style="margin:0 0 12px;line-height:1.6">{html.escape(msg)}</p>
  {f'<ul style="display:inline-block;text-align:left;margin:0 0 18px;padding-left:18px">{lista}</ul><br>' if lista else ''}
  <a href="{html.escape(link)}" style="display:inline-block;margin:6px 0 20px;padding:18px 26px;border-radius:14px;background:{destaque};color:{fundo};font-weight:900;text-decoration:none">{html.escape(botao)}</a>
  <p style="margin:0;font-size:13px;opacity:.85">Se o botão não abrir, copie este link:<br><a href="{html.escape(link)}" style="color:{destaque}">{html.escape(link)}</a></p>
  {suporte}
</div></body></html>"""
