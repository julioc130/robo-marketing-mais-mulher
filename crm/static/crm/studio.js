const contactData = document.getElementById("studio-contacts");
if (contactData) {
  const contacts = new Map(JSON.parse(contactData.textContent).map(contact => [String(contact.id), contact]));
  const recipientPicker = document.querySelector(".recipient-picker");
  const recipient = document.getElementById("recipient");
  const message = document.getElementById("chat-message");
  const chatRecipient = document.getElementById("chat-recipient");

  recipientPicker.hidden = false;
  recipient.addEventListener("change", () => {
    const contact = contacts.get(recipient.value);
    chatRecipient.textContent = `Para ${contact.name}`;
    message.textContent = contact.text;
  });
}

for (const picker of document.querySelectorAll("[data-file-picker]")) {
  const input = picker.querySelector('input[type="file"]');
  const filename = picker.querySelector("[data-file-name]");
  const updateFilename = () => {
    filename.textContent = input.files[0]?.name || "Nenhum arquivo selecionado";
  };
  picker.classList.add("file-picker-ready");
  input.addEventListener("change", () => requestAnimationFrame(updateFilename));
  updateFilename();
}

const filters = document.querySelector(".filters");
const rows = document.querySelectorAll("[data-result]");
if (filters && rows.length) {
  filters.hidden = false;
  const buttons = filters.querySelectorAll("button");
  const empty = document.getElementById("filter-empty");

  for (const button of buttons) {
    button.addEventListener("click", () => {
      const filter = button.dataset.filter;
      for (const option of buttons) {
        option.setAttribute("aria-pressed", String(option === button));
      }
      let visible = 0;
      for (const row of rows) {
        row.hidden = filter !== "all" && row.dataset.result !== filter;
        visible += Number(!row.hidden);
      }
      empty.hidden = visible > 0;
    });
  }
}
const evolutionPairingStatus = document.getElementById("evolution-pairing-status");
if (evolutionPairingStatus) {
  let checks = 0;
  const checkPairing = async () => {
    checks += 1;
    try {
      const response = await fetch(evolutionPairingStatus.dataset.statusUrl, {cache: "no-store"});
      if (response.redirected) return;
      if (response.ok) {
        const session = await response.json();
        if (session.state === "open" && session.number) {
          evolutionPairingStatus.textContent = `Número vinculado: ${session.number}`;
          document.querySelector(".pairing-card").hidden = true;
          return;
        }
      }
    } catch {
      // Keep the current QR visible while the provider is temporarily unavailable.
    }
    if (checks < 18) window.setTimeout(checkPairing, 7000);
  };
  checkPairing();
}
