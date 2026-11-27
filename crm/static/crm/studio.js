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
