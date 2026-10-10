// Platform and theme switch for mobile prototypes (sdlc-ux-mockups → "Mobile apps"). Copy to prototype/assets/.
// Reads ?platform=ios|android&theme=light|dark, sets <html data-platform data-theme>, keeps both parameters on
// every link between prototype pages, and fills <nav class="device-toolbar"> with switches. No build step,
// no network access (the dashboard serves the prototype with connect-src 'none').
(function () {
  "use strict";
  var params = new URLSearchParams(window.location.search);
  var root = document.documentElement;
  var platforms = (root.getAttribute("data-platforms") || "ios,android").split(",");
  var platform = params.get("platform");
  if (platforms.indexOf(platform) < 0) platform = platforms[0];
  var theme = params.get("theme") === "dark" ? "dark" : "light";
  root.setAttribute("data-platform", platform);
  root.setAttribute("data-theme", theme);

  function withState(href, overrides) {
    if (!href || /^(https?:|mailto:|tel:|#|javascript:)/i.test(href)) return href;
    var parts = href.split("#");
    var url = new URL(parts[0] || window.location.pathname, window.location.href);
    url.searchParams.set("platform", (overrides && overrides.platform) || platform);
    url.searchParams.set("theme", (overrides && overrides.theme) || theme);
    var relative = url.pathname.split("/").pop() + url.search;
    return parts.length > 1 ? relative + "#" + parts[1] : relative;
  }

  function link(label, href, current) {
    var a = document.createElement("a");
    a.textContent = label;
    a.href = href;
    if (current) a.setAttribute("aria-current", "true");
    return a;
  }

  document.addEventListener("DOMContentLoaded", function () {
    var anchors = document.querySelectorAll("a[href]");
    for (var i = 0; i < anchors.length; i++) {
      anchors[i].setAttribute("href", withState(anchors[i].getAttribute("href")));
    }
    var forms = document.querySelectorAll("form");
    for (var f = 0; f < forms.length; f++) {
      ["platform", "theme"].forEach(function (name) {
        var input = document.createElement("input");
        input.type = "hidden";
        input.name = name;
        input.value = name === "platform" ? platform : theme;
        forms[f].appendChild(input);
      });
    }
    var toolbar = document.querySelector("nav.device-toolbar");
    if (!toolbar) return;
    var here = window.location.pathname.split("/").pop() || "index.html";
    toolbar.appendChild(link("← index", withState("index.html")));
    if (platforms.length > 1) {
      platforms.forEach(function (p) {
        toolbar.appendChild(link(p === "ios" ? "iOS" : "Android", withState(here, { platform: p }), p === platform));
      });
    }
    toolbar.appendChild(link(theme === "dark" ? "Light" : "Dark",
      withState(here, { theme: theme === "dark" ? "light" : "dark" })));
  });
})();
