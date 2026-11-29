/* global document, window, URLSearchParams */
if (new URLSearchParams(window.location.search).get("embedded") === "1") {
  document.documentElement.classList.add("embedded");
}
document.getElementById("print-guide").addEventListener("click", () => window.print());
function updateCurrentSection() {
  const hash = window.location.hash || "#start";
  document.querySelectorAll("nav a").forEach((link) => {
    if (link.getAttribute("href") === hash) link.setAttribute("aria-current", "location");
    else link.removeAttribute("aria-current");
  });
}
window.addEventListener("hashchange", updateCurrentSection);
updateCurrentSection();
