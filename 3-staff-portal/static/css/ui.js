// Drawer controller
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

// Auto-dismiss flash toasts after 4s
document.addEventListener("DOMContentLoaded", () => {
  document.querySelectorAll(".flash, .toast").forEach((el) => {
    setTimeout(() => {
      el.style.opacity = "0";
      el.style.transition = "opacity 250ms ease-out";
      setTimeout(() => el.remove(), 260);
    }, 4000);
  });

  // Close drawer on backdrop click
  const bd = document.getElementById("drawerBackdrop");
  if (bd) bd.addEventListener("click", () => {
    document.querySelectorAll(".drawer.open").forEach((d) => d.classList.remove("open"));
    bd.classList.remove("open");
  });
});