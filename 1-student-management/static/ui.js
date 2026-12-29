
function openDrawer(id) {
  const el = document.getElementById(id);
  if (!el) return;
  el.classList.add("open");
  const bd = document.getElementById("drawerBackdrop");
  if (bd) bd.classList.add("open");
}
function closeDrawer(id) {
  const el = document.getElementById(id);
  if (!el) return;
  el.classList.remove("open");
  const bd = document.getElementById("drawerBackdrop");
  if (bd) bd.classList.remove("open");
}
document.addEventListener("DOMContentLoaded", function () {
  document.querySelectorAll(".flash").forEach(function (el) {
    setTimeout(function () {
      el.style.opacity = "0";
      setTimeout(function () { el.remove(); }, 250);
    }, 4500);
  });
  const bd = document.getElementById("drawerBackdrop");
  if (bd) bd.addEventListener("click", function () {
    document.querySelectorAll(".drawer.open").forEach(function (d) { d.classList.remove("open"); });
    bd.classList.remove("open");
  });
  document.querySelectorAll(".progress[data-pct]").forEach(function (el) {
    var pct = parseInt(el.dataset.pct, 10) || 0;
    if (pct > 100) pct = 100;
    if (pct < 0) pct = 0;
    var bar = el.querySelector("span");
    if (bar) bar.style.width = pct + "%";
  });
});
