(function () {
  "use strict";
  var script = document.currentScript;
  if (!script) return;

  var widgetOrigin = script.getAttribute("data-origin") || window.location.origin;
  var placement = script.getAttribute("data-placement") || "bottom-right";
  var lang = script.getAttribute("data-lang") || "en";
  var allowedHostsRaw = script.getAttribute("data-allowed-hosts") || window.location.host;
  var allowedHosts = allowedHostsRaw.split(",").map(function (h) { return h.trim().toLowerCase(); }).filter(Boolean);

  if (allowedHosts.indexOf(window.location.host.toLowerCase()) === -1) {
    console.warn("[DHRUVA AI Loader] Host not in data-allowed-hosts; widget blocked.");
    return;
  }

  var containerId = script.getAttribute("data-container-id");
  var target = containerId ? document.getElementById(containerId) : null;

  var iframe = document.createElement("iframe");
  iframe.id = "dhruva-ai-widget-frame";
  iframe.title = "DHRUVA AI Assistant (Hackathon Prototype)";
  iframe.src = widgetOrigin.replace(/\/$/, "") + "/widget?lang=" + encodeURIComponent(lang);
  iframe.setAttribute("allow", "microphone");
  iframe.setAttribute("sandbox", "allow-scripts allow-same-origin allow-forms allow-popups");
  iframe.style.border = "1px solid #334155";
  iframe.style.borderRadius = "16px";
  iframe.style.boxShadow = "0 20px 25px -5px rgba(0,0,0,0.25)";
  iframe.style.width = target ? "100%" : "400px";
  iframe.style.height = target ? "640px" : "600px";

  if (!target) {
    iframe.style.position = "fixed";
    iframe.style.bottom = "20px";
    iframe.style.zIndex = "9999";
    if (placement === "bottom-left") {
      iframe.style.left = "20px";
    } else {
      iframe.style.right = "20px";
    }
    document.body.appendChild(iframe);
  } else {
    target.appendChild(iframe);
  }

  window.addEventListener("message", function (event) {
    if (event.origin !== new URL(widgetOrigin).origin) return;
    if (!event.data || typeof event.data !== "object") return;
    if (event.data.type === "DHRUVA_READY") {
      console.info("[DHRUVA AI Loader] Verified widget ready (v" + (event.data.version || "1.0") + ").");
    }
  });
})();
