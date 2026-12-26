/* kit-ofertas: roda em todas as páginas (funil e checkout).
   Registra as etapas do funil (kit_eventos), guarda as UTMs da URL, carrega Utmify e o pixel da Meta configurados no oferta.json
   e expõe window.KIT para o checkout disparar os eventos. */
(function () {
  var c = window.KIT_OFERTA || {};

  // Rastreamento do funil (tabela kit_eventos, painel do Mont Info). Roda em toda página, inclusive no
  // checkout dentro do funil. Etapas: "visita", "checkout", "pix_copiado" e as do oferta.json "track.etapas"
  // ({nome, rotulo, texto | clique | url | seletor}); lead, Pix gerado, pago e app o servidor registra sozinho.
  (function () {
    var T = c.track || {};
    if (T.ativo === false || window.KIT_TRACK) return;
    function ls(k, v) { try { if (v === undefined) return localStorage.getItem(k); localStorage.setItem(k, v); } catch (e) {} return null; }
    function novoId() { return Date.now().toString(36) + Math.random().toString(36).slice(2, 12); }
    var vis = ls("kit_v");
    if (!/^[A-Za-z0-9_-]{8,40}$/.test(vis || "")) { vis = novoId(); ls("kit_v", vis); }
    function sessao() {  // nova sessão depois de 30 min parado
      var s = ls("kit_s"), agora = Date.now();
      if (!/^[A-Za-z0-9_-]{8,40}$/.test(s || "") || agora - (+ls("kit_s_t") || 0) > 1800000) { s = novoId(); ls("kit_s", s); }
      ls("kit_s_t", String(agora));
      return s;
    }
    var fila = [], timer = null;
    function enviar() {
      timer = null;
      if (!fila.length) return;
      var utm = {}; try { utm = JSON.parse(localStorage.getItem("kit_utm") || "{}"); } catch (e) {}
      var corpo = JSON.stringify({ v: vis, s: sessao(), utm: utm, ev: fila.splice(0, 30) });
      try { if (navigator.sendBeacon && navigator.sendBeacon("/api/t", new Blob([corpo], { type: "application/json" }))) return; } catch (e) {}
      try { fetch("/api/t", { method: "POST", body: corpo, headers: { "Content-Type": "application/json" }, keepalive: true }); } catch (e) {}
    }
    // Cada etapa conta uma vez por sessão. Devolve true se registrou agora.
    function etapa(nome, dados, pedidoId) {
      if (!/^[a-z0-9_]{1,40}$/.test(String(nome || ""))) return false;
      var s = sessao(), feitas = {};
      try { feitas = JSON.parse(ls("kit_t") || "{}"); } catch (e) {}
      if (feitas.s !== s) feitas = { s: s, e: [] };
      if (feitas.e.indexOf(nome) >= 0) return false;
      feitas.e.push(nome); ls("kit_t", JSON.stringify(feitas));
      fila.push({ e: nome, p: (location.pathname + location.hash).slice(0, 200), d: dados || undefined, id: pedidoId || undefined });
      if (!timer) timer = setTimeout(enviar, 1000);
      return true;
    }
    window.KIT_TRACK = etapa;
    addEventListener("pagehide", enviar);
    document.addEventListener("visibilitychange", function () { if (document.visibilityState === "hidden") enviar(); });

    // Todo fetch/XHR para /api/ leva visitante e sessão: o servidor liga lead, Pix e pagamento a esta visita.
    function nossa(u) { try { var x = new URL(u, location.href); return x.origin === location.origin && /^\/api\/(?!t$)/.test(x.pathname); } catch (e) { return false; } }
    var fetch0 = window.fetch;
    if (fetch0) window.fetch = function (u, o) {
      try {
        if (nossa(typeof u === "string" || u instanceof URL ? String(u) : u && u.url)) {
          o = Object.assign({}, o || {});
          var h = new Headers(o.headers || (u && u.headers) || {});
          h.set("x-kit-v", vis); h.set("x-kit-s", sessao()); o.headers = h;
        }
      } catch (e) {}
      return fetch0.call(this, u, o);
    };
    var abre0 = XMLHttpRequest.prototype.open, envia0 = XMLHttpRequest.prototype.send;
    XMLHttpRequest.prototype.open = function (m, u) { this._kitNossa = nossa(String(u)); return abre0.apply(this, arguments); };
    XMLHttpRequest.prototype.send = function () {
      if (this._kitNossa) { try { this.setRequestHeader("x-kit-v", vis); this.setRequestHeader("x-kit-s", sessao()); } catch (e) {} }
      return envia0.apply(this, arguments);
    };

    var caminho = location.pathname;
    var ehCheckout = /^\/pagamento(\/|$)/.test(caminho) || (c.checkout && c.checkout.pagina &&
      caminho.replace(/\/$/, "") === String(c.checkout.pagina).replace(/\/index\.html$/, "").replace(/\/$/, ""));
    if (ehCheckout) {
      etapa("checkout", null, new URLSearchParams(location.search).get("id"));
      var copiou = function () { etapa("pix_copiado", null, new URLSearchParams(location.search).get("id")); };
      document.addEventListener("copy", copiou, true);
      document.addEventListener("click", function (e) {
        var b = e.target && e.target.closest && e.target.closest("button,a,[role=button]");
        if (b && /copiar|copia e cola/i.test(b.textContent || "")) copiou();
      }, true);
      return;
    }
    if (/^\/(app|_kit|acesso)(\/|$)/.test(caminho)) return;
    etapa("visita");

    // Etapas da oferta: texto que aparece na tela, clique num botão, endereço ou elemento que aparece.
    var regras = (T.etapas || []).filter(function (r) { return r && r.nome && (r.texto || r.clique || r.url || r.seletor); });
    if (!regras.length) return;
    function baixo(t) { return String(t || "").toLowerCase().replace(/\s+/g, " ").trim(); }
    function ver() {
      var texto = null;
      regras.forEach(function (r) {
        if (r.url) {
          var u = String(r.url), atual = u.charAt(0) === "#" ? location.hash : location.pathname;
          if (u.slice(-1) === "*" ? atual.indexOf(u.slice(0, -1)) === 0 : atual.replace(/\/$/, "") === u.replace(/\/$/, "")) etapa(r.nome);
        }
        if (r.seletor) { try { var el = document.querySelector(r.seletor); if (el && el.getClientRects().length) etapa(r.nome); } catch (e) {} }
        if (r.texto) {
          if (texto === null) texto = baixo(document.body && document.body.innerText);
          if (texto.indexOf(baixo(r.texto)) >= 0) etapa(r.nome);
        }
      });
    }
    var agendado = null;
    function agendar() { if (!agendado) agendado = setTimeout(function () { agendado = null; ver(); }, 400); }
    if (regras.some(function (r) { return r.texto || r.seletor; })) {
      new MutationObserver(agendar).observe(document.documentElement, { childList: true, subtree: true, characterData: true });
    }
    ["pushState", "replaceState"].forEach(function (m) {
      var orig = history[m];
      history[m] = function () { var r = orig.apply(this, arguments); agendar(); return r; };
    });
    addEventListener("popstate", agendar); addEventListener("hashchange", agendar);
    document.addEventListener("click", function (e) {
      var b = e.target && e.target.closest && e.target.closest("button,a,[role=button],input[type=submit],label");
      if (!b) return;
      var t = baixo(b.textContent || b.value);
      regras.forEach(function (r) { if (r.clique && t.indexOf(baixo(r.clique)) >= 0) etapa(r.nome); });
      agendar();
    }, true);
    if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", ver); else ver();
  })();
  // Checkout aberto como etapa dentro do funil (iframe): usa o KIT da página do funil (mesmo pixel, UTMs e cookies).
  try { if (window.parent !== window && window.parent.KIT) { window.KIT = window.parent.KIT; window.KIT_EMBUTIDO = true; return; } } catch (e) {}
  var CAMPOS = ["src", "sck", "utm_source", "utm_campaign", "utm_medium", "utm_content", "utm_term", "fbclid", "gclid", "xcod"];
  var q = new URLSearchParams(location.search);
  try {
    var salvas = JSON.parse(localStorage.getItem("kit_utm") || "{}"), mudou = false;
    CAMPOS.forEach(function (k) { var v = q.get(k); if (v) { salvas[k] = v.slice(0, 250); mudou = true; } });
    if (mudou) localStorage.setItem("kit_utm", JSON.stringify(salvas));
    if (q.get("fbclid")) localStorage.setItem("kit_fbc", "fb.1." + Date.now() + "." + q.get("fbclid"));
  } catch (e) {}

  function script(src, attrs) {
    var s = document.createElement("script");
    s.src = src; s.async = true; s.defer = true;
    Object.keys(attrs || {}).forEach(function (k) { s.setAttribute(k, attrs[k]); });
    document.head.appendChild(s);
  }

  // Utmify
  var u = c.utmify || {};
  if (u.pixelId) {
    window.pixelId = u.pixelId;
    script("https://cdn.utmify.com.br/scripts/pixel/pixel.js");
  }
  if (u.scriptUtms !== false) {
    script("https://cdn.utmify.com.br/scripts/utms/latest.js", { "data-utmify-prevent-xcod-sck": "", "data-utmify-prevent-subids": "" });
  }

  // Pixel da Meta (o mesmo Purchase também sai pelo servidor, com o mesmo eventID).
  // Desligado em ambiente local (onde roda o MODO_TESTE), para testes não sujarem o pixel real.
  var local = /^(localhost|127\.0\.0\.1|\[::1\]|.+\.localhost)$/.test(location.hostname);
  var pixels = local ? [] : ((c.meta || {}).pixels || []).filter(Boolean);
  if (local && ((c.meta || {}).pixels || []).length) console.info("[kit] pixel da Meta desligado no ambiente local");
  if (pixels.length && !window.fbq) {
    !function (f, b, e, v, n, t, s) { if (f.fbq) return; n = f.fbq = function () { n.callMethod ? n.callMethod.apply(n, arguments) : n.queue.push(arguments); }; if (!f._fbq) f._fbq = n; n.push = n; n.loaded = !0; n.version = "2.0"; n.queue = []; t = b.createElement(e); t.async = !0; t.src = v; s = b.getElementsByTagName(e)[0]; s.parentNode.insertBefore(t, s); }(window, document, "script", "https://connect.facebook.net/en_US/fbevents.js");
    pixels.forEach(function (p) { window.fbq("init", String(p)); });
    window.fbq("track", "PageView");
  }

  function cookie(n) { var m = document.cookie.match(new RegExp("(?:^|; )" + n + "=([^;]*)")); return m ? decodeURIComponent(m[1]) : ""; }
  function umaVez(chave) { try { if (localStorage.getItem(chave)) return false; localStorage.setItem(chave, "1"); } catch (e) {} return true; }

  window.KIT = {
    utm: function () { try { return JSON.parse(localStorage.getItem("kit_utm") || "{}"); } catch (e) { return {}; } },
    meta: function () {
      var fbc = cookie("_fbc"); try { fbc = fbc || localStorage.getItem("kit_fbc") || ""; } catch (e) {}
      return { fbp: cookie("_fbp"), fbc: fbc, url: location.href.split("#")[0].slice(0, 250) };
    },
    // evento("Purchase", {value: 19.9, currency: "BRL"}, "id-do-pedido"): dispara uma vez por eventID.
    // etapa("assistiu_video", {segundos: 30}): etapa do funil no rastreamento próprio (kit_eventos), uma vez por sessão.
    // O nome precisa estar em "track.etapas" no oferta.json (o servidor ignora nomes desconhecidos).
    etapa: function (nome, dados, pedidoId) { return window.KIT_TRACK ? window.KIT_TRACK(nome, dados, pedidoId) : false; },
    evento: function (nome, dados, eventID) {
      if (!window.fbq || !pixels.length) return;
      if (eventID && !umaVez("kit_ev_" + nome + "_" + eventID)) return;
      window.fbq("track", nome, dados || {}, eventID ? { eventID: eventID } : undefined);
    }
  };

  // Checkout na mesma página: links/janelas para /pagamento viram uma etapa do funil, sem trocar de página.
  // Desliga com "checkout": {"mesmaPagina": false}. Só com a página de pagamento do kit (sem checkout.pagina).
  var ck = c.checkout || {};
  if (ck.mesmaPagina === false || ck.pagina || /^\/(pagamento|_kit|app|acesso)(\/|$)/.test(location.pathname)) return;
  var etapa = null;
  function ehCheckout(u) {
    try { var x = new URL(u, location.href); return x.origin === location.origin && /^\/pagamento\/?$/.test(x.pathname) ? x : null; } catch (e) { return null; }
  }
  function abrir(x) {
    if (etapa) return;
    var t = c.tema || {};
    // Fica invisível até a página de pagamento avisar que está pronta (sem "Carregando..." nem tela branca piscando).
    etapa = document.createElement("div");
    etapa.id = "kit-etapa-checkout";
    etapa.setAttribute("role", "dialog"); etapa.setAttribute("aria-label", "Pagamento");
    etapa.style.cssText = "position:fixed;inset:0;z-index:2147483000;background:" + (t.fundo || "#fff") + ";opacity:0;transition:opacity .18s ease";
    var quadro = document.createElement("iframe");
    x.searchParams.set("etapa", "1");
    quadro.src = x.pathname + x.search;
    quadro.title = "Pagamento";
    quadro.style.cssText = "border:0;width:100%;height:100%;display:block;background:transparent;color-scheme:normal";
    quadro.setAttribute("allowtransparency", "true");
    etapa.appendChild(quadro);
    document.body.appendChild(etapa);
    var mostrou = false;
    window.KIT._checkoutPronto = function () {
      if (mostrou || !etapa) return; mostrou = true;
      etapa.style.opacity = "1"; document.documentElement.style.overflow = "hidden";
    };
    setTimeout(function () { if (window.KIT._checkoutPronto) window.KIT._checkoutPronto(); }, 3000);  // garantia
    history.pushState(Object.assign({}, history.state || {}, { kitCheckout: 1 }), "", location.href);
  }
  function fechar() {
    if (!etapa) return;
    etapa.remove(); etapa = null; document.documentElement.style.overflow = "";
  }
  // O voltar do navegador fecha a etapa (e não dispara o "back redirect" do funil).
  window.addEventListener("popstate", function (e) { if (etapa) { e.stopImmediatePropagation(); fechar(); } }, true);
  document.addEventListener("click", function (e) {
    var a = e.target && e.target.closest && e.target.closest("a[href]");
    var x = a && ehCheckout(a.href);
    if (!x || e.ctrlKey || e.metaKey || e.shiftKey) return;
    e.preventDefault(); abrir(x);
  }, true);
  var abrirJanela = window.open;
  window.open = function (u) { var x = u && ehCheckout(String(u)); if (x) { abrir(x); return null; } return abrirJanela.apply(window, arguments); };
  window.KIT.fecharCheckout = function () { if (etapa) history.back(); };
  window.KIT.abrirCheckout = function (u) { var x = ehCheckout(u || "/pagamento"); if (x) abrir(x); };
})();
