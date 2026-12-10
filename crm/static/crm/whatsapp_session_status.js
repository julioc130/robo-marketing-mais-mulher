const sessionStatus = document.querySelector("[data-session-status-url]");

if (sessionStatus) {
  async function refreshSessionStatus() {
    if (!document.hidden) {
      try {
        const response = await fetch(sessionStatus.dataset.sessionStatusUrl, { cache: "no-store" });
        if (response.ok && !response.redirected) {
          const { state } = await response.json();
          if (state !== sessionStatus.dataset.state && state !== "unknown") {
            window.location.reload();
            return;
          }
        }
      } catch {
        // A próxima consulta pode recuperar uma falha temporária.
      }
    }
    window.setTimeout(refreshSessionStatus, 10000);
  }

  window.setTimeout(refreshSessionStatus, 10000);
}
