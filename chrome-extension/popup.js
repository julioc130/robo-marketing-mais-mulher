import { customerFormUrl, sourceUrl } from "./links.js";

const form = document.querySelector("#prospect");
const panel = document.querySelector("#panel");
const source = document.querySelector("#source");
const status = document.querySelector("#status");
const button = form.querySelector("button");
const defaultPanel = "http://127.0.0.1:8000/admin/";

async function loadPage() {
  const [{ panelAddress }, [tab]] = await Promise.all([
    chrome.storage.local.get("panelAddress"),
    chrome.tabs.query({ active: true, currentWindow: true }),
  ]);
  panel.value = panelAddress || defaultPanel;
  if (!tab?.url || !/^https?:\/\//i.test(tab.url)) return;
  const url = new URL(tab.url);
  if (/^(www\.)?google\.(com|com\.br)$/.test(url.hostname) && !url.pathname.startsWith("/maps/")) return;
  source.value = sourceUrl(tab.url);
  form.elements.namedItem("name").value = (tab.title || "").replace(/\s+[-–|]\s+Google Maps$/, "").slice(0, 200);
}

form.addEventListener("submit", async event => {
  event.preventDefault();
  status.textContent = "";
  button.disabled = true;
  try {
    const fields = Object.fromEntries(new FormData(form));
    const url = customerFormUrl(panel.value, fields, source.value.trim(), document.querySelector("#official").checked);
    await chrome.storage.local.set({ panelAddress: panel.value });
    await chrome.tabs.create({ url });
    window.close();
  } catch (error) {
    status.textContent = error.message;
  } finally {
    button.disabled = false;
  }
});

loadPage().catch(() => {
  panel.value = defaultPanel;
  status.textContent = "Preencha os dados da página manualmente.";
});
