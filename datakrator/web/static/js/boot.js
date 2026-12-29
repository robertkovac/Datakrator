// Datakrator – runs before the first paint (a plain script in <head>, not a module): the theme and the start
// screen, so there is no flash of the light theme and none of the program before the start screen; app.js takes over
(function () {
  var d = document.documentElement, s = {}, t;
  try { s = JSON.parse(localStorage.getItem("dbw:settings") || "{}") || {}; } catch (e) { /* no storage */ }
  var pref = s.theme || "system";
  try { t = JSON.parse(localStorage.getItem("dbw:theme") || "null"); } catch (e) { t = null; }
  if (pref === "light" || pref === "dark" || pref === "datakrator") t = pref;
  else if (pref === "system" || !t) t = matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light";
  d.dataset.theme = t === "datakrator" ? "dark" : t;
  if (t === "datakrator") d.dataset.palette = "datakrator";
  var once = false;
  try { once = sessionStorage.getItem("dbw:splash") === "1"; } catch (e) { /* no storage */ }
  if (s.splash !== false && !once && !/[?&]tab=/.test(location.search) && !/[?&]nosplash\b/.test(location.search)) d.classList.add("splash-on");
})();
