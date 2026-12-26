/* Comportamento do funil clonado do Inlead: etapas, opções, botões, loading, revelação por tempo e carrossel.
   O HTML vem pronto do ferramentas/funil/montar_funil.py; window.FUNIL traz destinos e tempos. */
(function () {
  var C = window.FUNIL || { etapas: [] }, etapas = C.etapas;

  // Igual ao Inlead: o quiz só abre no celular; no computador vai para a bio.
  if (C.desktopPara && !/Android|iPhone|iPad|iPod|Mobile|webOS|BlackBerry|Opera Mini|IEMobile/i.test(navigator.userAgent)) {
    location.replace(C.desktopPara + location.search);
    return;
  }

  var atual = 0, hist = [], timers = [], respostas = {};
  function $id(id) { return document.getElementById(id); }
  function passo(i) { return $id("step_" + etapas[i].id); }
  function limpar() { timers.forEach(function (t) { clearTimeout(t); clearInterval(t); }); timers = []; }

  function indice(dest) {
    if (dest === "next") return atual + 1;
    for (var i = 0; i < etapas.length; i++) if (etapas[i].id === dest) return i;
    return -1;
  }
  function ir(dest) {
    if (/^(\/|https?:)/.test(dest)) return sair(dest);
    var i = indice(dest);
    if (i < 0 || i >= etapas.length) return;
    hist.push(atual);
    mostrar(i);
  }
  function sair(url) {
    var q = location.search;
    if (q && url.indexOf("?") < 0 && url.charAt(0) === "/") url += q;
    location.href = url;
  }
  function mostrar(i) {
    limpar();
    passo(atual).hidden = true;
    atual = i;
    passo(i).hidden = false;
    window.scrollTo(0, 0);
    iniciar(etapas[i]);
  }

  function iniciar(e) {
    // rastreamento do funil (kit_eventos): trocar de etapa só muda o "hidden", que o kit não observa.
    // O kit confere a tela a cada replaceState, então avisamos assim (etapas que avançam sozinhas, como o "analisando").
    try { history.replaceState(history.state, ""); } catch (err) {}
    var s = passo(etapas.indexOf(e));
    // vídeo: monta o player só quando a etapa abre (como o Inlead)
    [].forEach.call(s.querySelectorAll("[data-onload]"), function (f) {
      var cod = f.getAttribute("data-onload"); f.removeAttribute("data-onload");
      try { new Function(cod).call(f); } catch (err) {}
    });
    // blocos que aparecem N segundos depois de abrir a etapa (effects.starts)
    e.revelar.forEach(function (r) {
      var d = $id(r.el); if (!d) return;
      d.classList.add("layer-reveal", "is-collapsed"); d.classList.remove("is-settled");
      timers.push(setTimeout(function () {
        d.classList.remove("is-collapsed");
        setTimeout(function () { d.classList.add("is-settled"); }, 350);
        // rastreamento do funil (kit_eventos): o botão de compra apareceu
        if (window.KIT && window.KIT.etapa && d.querySelector('[data-href="/pagamento"]')) window.KIT.etapa("oferta_liberada");
      }, r.segundos * 1000));
    });
    e.loadings.forEach(function (L) {
      var d = $id(L.el); if (!d) return;
      var pct = d.querySelector(".justify-end"), barra = d.querySelector(".progress");
      timers.push(setTimeout(function () {
        var t0 = Date.now(), dur = L.segundos * 1000;
        var iv = setInterval(function () {
          var p = Math.min(100, Math.round((Date.now() - t0) / dur * 100));
          if (pct) pct.textContent = p + "%";
          if (barra) barra.style.width = p + "%";
          if (p >= 100) { clearInterval(iv); timers.push(setTimeout(function () { ir(L.destino); }, 300)); }
        }, 50);
        timers.push(iv);
      }, (L.inicio || 0) * 1000));
    });
    [].forEach.call(s.querySelectorAll(".swiper"), carrossel);
  }

  function opcaoDe(alvo) {
    var item = alvo.closest(".group\\/item");
    if (!item) return null;
    var e = etapas[atual];
    for (var k = 0; k < e.opcoes.length; k++) {
      var cx = $id(e.opcoes[k].el);
      if (cx && cx.contains(item)) {
        var itens = [].slice.call(cx.querySelectorAll(".group\\/item"));
        return { op: e.opcoes[k], cx: cx, item: item, i: itens.indexOf(item), itens: itens };
      }
    }
    return null;
  }
  function guardar(op, itens) {
    respostas[op.el] = itens.map(function (it, i) { return it.classList.contains("active") ? op.valores[i] : null; }).filter(Boolean);
    try { localStorage.setItem("funil_respostas", JSON.stringify(respostas)); } catch (err) {}
  }

  document.addEventListener("click", function (ev) {
    var o = opcaoDe(ev.target);
    if (o) {
      ev.preventDefault();
      if (o.op.multipla) { o.item.classList.toggle("active"); guardar(o.op, o.itens); return; }
      o.itens.forEach(function (it) { it.classList.remove("active"); });
      o.item.classList.add("active");
      guardar(o.op, o.itens);
      var dest = o.op.destinos[o.i] || "next";
      timers.push(setTimeout(function () { ir(dest); }, 350));
      return;
    }
    var e = etapas[atual], s = passo(atual);
    for (var k = 0; k < e.botoes.length; k++) {
      var cx = $id(e.botoes[k].el);
      if (cx && s.contains(cx) && cx.contains(ev.target) && ev.target.closest("button, a")) {
        ev.preventDefault();
        var b = e.botoes[k];
        if (b.tipo !== "redirect") {
          var falta = e.opcoes.some(function (op) { var c = $id(op.el); return op.obrigatorio && c && !c.querySelector(".group\\/item.active"); });
          if (falta) return;
        }
        ir(b.destino);
        return;
      }
    }
    var volta = ev.target.closest("button");
    if (volta && volta.querySelector(".lucide-arrow-left") && s.contains(volta) && hist.length) {
      ev.preventDefault();
      limpar(); passo(atual).hidden = true; atual = hist.pop(); passo(atual).hidden = false; window.scrollTo(0, 0); iniciar(etapas[atual]);
    }
  });

  // carrossel (swiper) centralizado, com arrastar e bolinhas
  function carrossel(sw) {
    if (sw._ok) return; sw._ok = true;
    var wr = sw.querySelector(".swiper-wrapper"), slides = [].slice.call(wr.children), idx = 0, x0 = null;
    var raiz = sw.closest("[data-layer-id]") || sw.parentNode;
    var bolas = [].slice.call(raiz.querySelectorAll(".swiper-pagination-bullet"));
    function por() {
      var w = slides[0].offsetWidth, gap = parseFloat(getComputedStyle(slides[0]).marginRight) || 0;
      var off = (sw.offsetWidth - w) / 2;
      wr.style.transitionDuration = "300ms";
      wr.style.transform = "translate3d(" + (off - idx * (w + gap)) + "px,0,0)";
      slides.forEach(function (sl, i) {
        sl.classList.toggle("swiper-slide-active", i === idx);
        sl.classList.toggle("swiper-slide-next", i === idx + 1);
        sl.classList.toggle("swiper-slide-prev", i === idx - 1);
      });
      bolas.forEach(function (b, i) {
        b.classList.toggle("swiper-pagination-bullet-active", i === idx);
        b.classList.toggle("swiper-pagination-bullet-active-main", i === idx);
      });
    }
    function ir2(n) { idx = Math.max(0, Math.min(slides.length - 1, n)); por(); }
    sw.addEventListener("pointerdown", function (e) { x0 = e.clientX; });
    window.addEventListener("pointerup", function (e) {
      if (x0 === null) return; var dx = e.clientX - x0; x0 = null;
      if (Math.abs(dx) > 30) ir2(idx + (dx < 0 ? 1 : -1));
    });
    sw.addEventListener("touchstart", function (e) { x0 = e.touches[0].clientX; }, { passive: true });
    sw.addEventListener("touchend", function (e) {
      if (x0 === null) return; var dx = e.changedTouches[0].clientX - x0; x0 = null;
      if (Math.abs(dx) > 30) ir2(idx + (dx < 0 ? 1 : -1));
    });
    bolas.forEach(function (b, i) { b.addEventListener("click", function () { ir2(i); }); });
    window.addEventListener("resize", por);
    setTimeout(por, 0);
  }

  iniciar(etapas[0]);
})();
