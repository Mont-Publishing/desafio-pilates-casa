/* kit-ofertas: roda em todas as páginas (funil e checkout).
   Guarda as UTMs da URL, carrega Utmify e o pixel da Meta configurados no oferta.json
   e expõe window.KIT para o checkout disparar os eventos. */
(function () {
  var c = window.KIT_OFERTA || {};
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
    evento: function (nome, dados, eventID) {
      if (!window.fbq || !pixels.length) return;
      if (eventID && !umaVez("kit_ev_" + nome + "_" + eventID)) return;
      window.fbq("track", nome, dados || {}, eventID ? { eventID: eventID } : undefined);
    }
  };
})();
