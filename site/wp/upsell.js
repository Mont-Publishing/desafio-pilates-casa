/* Upsell do cardápio: no lugar do checkout da OnProfit, gera o Pix aqui mesmo (POST /api/ext/upsell)
   com os dados da compra que acabou de ser paga (?id= do pedido) e leva para /obrigado/ quando pagar. */
(function () {
  var id = new URLSearchParams(location.search).get("id") || "";
  var local = /^(localhost|127\.0\.0\.1|\[::1\]|.+\.localhost)$/.test(location.hostname);
  var css = document.createElement("style");
  css.textContent =
    "#upx{position:fixed;inset:0;background:rgba(0,0,0,.6);z-index:99999;display:flex;align-items:center;justify-content:center;padding:16px;font-family:Poppins,Arial,sans-serif}" +
    "#upx .cx{background:#fff;color:#222;border-radius:16px;max-width:380px;width:100%;padding:22px 20px;text-align:center;box-shadow:0 10px 40px rgba(0,0,0,.3);max-height:96vh;overflow:auto}" +
    "#upx h3{margin:0 0 4px;font-size:19px;font-weight:700}#upx .v{font-size:26px;font-weight:800;color:#1c9b4c;margin:4px 0 10px}" +
    "#upx img{width:220px;height:220px;max-width:100%;margin:4px auto 10px;display:block}" +
    "#upx textarea{width:100%;height:64px;font-size:12px;border:1px solid #ddd;border-radius:8px;padding:8px;resize:none;box-sizing:border-box}" +
    "#upx button{width:100%;border:0;border-radius:10px;padding:14px;font-size:16px;font-weight:700;cursor:pointer;margin-top:10px;font-family:inherit}" +
    "#upx .cp{background:#1c9b4c;color:#fff}#upx .fe{background:#eee;color:#444}#upx .dev{background:#fff3cd;color:#7a5b00}" +
    "#upx .st{font-size:14px;color:#555;margin-top:12px}#upx .er{color:#c62828;font-size:14px;margin:10px 0}";
  document.head.appendChild(css);

  var caixa, timer;
  function fechar() { clearInterval(timer); if (caixa) caixa.remove(); caixa = null; }
  function abrir(html) {
    fechar();
    caixa = document.createElement("div"); caixa.id = "upx";
    caixa.innerHTML = '<div class="cx">' + html + "</div>";
    caixa.addEventListener("click", function (e) { if (e.target === caixa) fechar(); });
    document.body.appendChild(caixa);
    return caixa;
  }
  function erro(msg) {
    abrir('<h3>Ops!</h3><div class="er">' + msg + '</div><button class="fe">Fechar</button>')
      .querySelector(".fe").onclick = fechar;
  }
  function brl(c) { return "R$ " + (c / 100).toFixed(2).replace(".", ","); }

  function pago(pedido, valor) {
    clearInterval(timer);
    if (window.KIT && window.KIT.etapa) window.KIT.etapa("upsell_pago", { valor: valor }, pedido);
    if (window.KIT) window.KIT.evento("Purchase", { value: valor / 100, currency: "BRL" }, pedido);
    location.href = "/obrigado/";
  }

  function mostrarPix(r) {
    var p = r.pix;
    var c = abrir(
      "<h3>Cardápio anti-inflamatório</h3><div class=\"v\">" + brl(p.valor) + "</div>" +
      '<img alt="QR Code do Pix" src="' + p.qrCodeImage + '">' +
      '<textarea readonly>' + p.brCode + "</textarea>" +
      '<button class="cp">COPIAR CÓDIGO PIX</button>' +
      (local ? '<button class="dev">Simular pagamento (só no teste local)</button>' : "") +
      '<div class="st">Aguardando o pagamento... assim que pagar, esta página avança sozinha.</div>' +
      '<button class="fe">Fechar</button>');
    c.querySelector(".cp").onclick = function () {
      var t = c.querySelector("textarea"); t.select();
      (navigator.clipboard ? navigator.clipboard.writeText(p.brCode) : Promise.reject()).catch(function () { document.execCommand("copy"); });
      this.textContent = "CÓDIGO COPIADO!";
      if (window.KIT && window.KIT.etapa) window.KIT.etapa("upsell_copiou", null, r.id);
    };
    c.querySelector(".fe").onclick = fechar;
    if (local) c.querySelector(".dev").onclick = function () { fetch("/api/dev/pagar?id=" + encodeURIComponent(r.id), { method: "POST" }); };
    timer = setInterval(function () {
      fetch("/api/pix/status?id=" + encodeURIComponent(r.id)).then(function (x) { return x.json(); }).then(function (s) {
        if (s.pago) pago(r.id, p.valor);
        else if (s.expirado) { clearInterval(timer); erro("O Pix expirou. Clique no botão de novo para gerar outro."); }
      }).catch(function () {});
    }, 4000);
  }

  document.addEventListener("click", function (e) {
    var a = e.target.closest('a[href="#comprar-cardapio"]');
    if (!a) return;
    e.preventDefault();
    if (window.KIT && window.KIT.etapa) window.KIT.etapa("upsell_quer", null, id);
    if (!id) return erro("Não encontramos sua compra. Fale com o suporte.");
    abrir('<h3>Gerando seu Pix...</h3><div class="st">Só um instante.</div>');
    fetch("/api/ext/upsell", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ id: id }) })
      .then(function (x) { return x.json().then(function (j) { return { ok: x.ok, j: j }; }); })
      .then(function (r) {
        if (!r.ok) return erro(r.j.erro || "Não foi possível gerar o Pix agora.");
        if (r.j.pago) return pago(r.j.id, r.j.valor || 0);
        mostrarPix(r.j);
      })
      .catch(function () { erro("Sem conexão. Tente de novo."); });
  });
})();
