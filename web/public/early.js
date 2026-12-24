// Applies the reader's choices before the first paint, so that the page does not jump.
(function () {
  const root = document.documentElement;
  const dark = matchMedia("(prefers-color-scheme: dark)");
  function apply() {
    let look = {};
    try {
      look = JSON.parse(localStorage.getItem("synopsis.look") || "{}");
    } catch {}
    root.dataset.size = look.size || "normal";
    root.dataset.theme = look.theme || (dark.matches ? "dark" : "light");
  }
  apply();
  dark.addEventListener("change", apply);
  addEventListener("synopsis:look", apply);
})();
