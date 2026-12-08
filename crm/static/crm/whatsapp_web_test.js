const testPanel = document.getElementById("whatsapp-web-test");
const attachmentField = document.getElementById("whatsapp-test-attachment-field");
const attachmentInput = document.getElementById("whatsapp-test-attachment");
const attachmentError = document.getElementById("whatsapp-test-attachment-error");
const automatic = Boolean(testPanel.querySelector("[data-whatsapp-send]"));
const attachmentPreview = testPanel.querySelector("[data-attachment-preview]");
const documentViewer = attachmentPreview.querySelector("[data-attachment-document]");
const imageViewer = attachmentPreview.querySelector("[data-attachment-image]");
const videoViewer = attachmentPreview.querySelector("[data-attachment-video]");
const canvasContainer = documentViewer.querySelector("[data-pdf-canvas]");
const pdfStatus = documentViewer.querySelector("[data-pdf-status]");
const pagination = documentViewer.querySelector("[data-pdf-pagination]");
const previousPage = pagination.querySelector('[data-pdf-step="-1"]');
const nextPage = pagination.querySelector('[data-pdf-step="1"]');
const pageCount = pagination.querySelector("[data-pdf-count]");
const pdfAssetsUrl = new URL("./vendor/pdfjs/6.5.438/", document.currentScript.src);
const mediaTypes = new Map([
  ["pdf", "application/pdf"],
  ["jpg", "image/jpeg"],
  ["jpeg", "image/jpeg"],
  ["png", "image/png"],
  ["webp", "image/webp"],
]);
if (videoViewer) mediaTypes.set("mp4", "video/mp4");
let attachment;
let attachmentUrl = "";
let attachmentType = "";
let submitting = false;
let pdfLoadingTask;
let pdfDocument;
let pageNumber = 0;

attachmentField.hidden = false;

function resetPdfPreview() {
  pdfLoadingTask?.destroy().catch(() => {});
  pdfLoadingTask = undefined;
  pdfDocument = undefined;
  pageNumber = 0;
  canvasContainer.replaceChildren();
  canvasContainer.hidden = true;
  pagination.hidden = true;
  pdfStatus.hidden = true;
}

function showPdfError() {
  pdfStatus.textContent = "Não foi possível exibir a página aqui. Abra ou baixe o arquivo para conferir.";
  pdfStatus.hidden = false;
}

async function renderPdfPage(number) {
  const activeDocument = pdfDocument;
  previousPage.disabled = true;
  nextPage.disabled = true;
  try {
    const page = await activeDocument.getPage(number);
    if (activeDocument !== pdfDocument) return;
    const size = page.getViewport({scale: 1});
    const viewport = page.getViewport({scale: Math.min(1050 / size.width, 1450 / size.height)});
    const canvas = document.createElement("canvas");
    canvas.width = Math.ceil(viewport.width);
    canvas.height = Math.ceil(viewport.height);
    canvas.setAttribute("aria-label", `Página ${number} de ${activeDocument.numPages}`);
    await page.render({canvas, viewport}).promise;
    if (activeDocument !== pdfDocument) return;
    canvasContainer.replaceChildren(canvas);
    canvasContainer.hidden = false;
    canvasContainer.scrollTop = 0;
    pageNumber = number;
    pageCount.textContent = `Página ${number} de ${activeDocument.numPages}`;
    pagination.hidden = activeDocument.numPages < 2;
    pdfStatus.hidden = true;
  } catch {
    if (activeDocument === pdfDocument) showPdfError();
  } finally {
    if (activeDocument === pdfDocument) {
      previousPage.disabled = pageNumber <= 1;
      nextPage.disabled = pageNumber >= activeDocument.numPages;
    }
  }
}

async function loadPdfPreview(file) {
  pdfStatus.textContent = "Carregando prévia do PDF…";
  pdfStatus.hidden = false;
  try {
    const pdfjs = await import(new URL("pdf.min.mjs", pdfAssetsUrl).href);
    const data = new Uint8Array(await file.arrayBuffer());
    if (file !== attachment) return;
    pdfjs.GlobalWorkerOptions.workerSrc = new URL("pdf.worker.min.mjs", pdfAssetsUrl).href;
    const task = pdfjs.getDocument({
      data, isEvalSupported: false, useSystemFonts: true,
      cMapUrl: new URL("cmaps/", pdfAssetsUrl).href, cMapPacked: true,
      standardFontDataUrl: new URL("standard_fonts/", pdfAssetsUrl).href,
      wasmUrl: new URL("wasm/", pdfAssetsUrl).href,
      iccUrl: new URL("iccs/", pdfAssetsUrl).href,
    });
    pdfLoadingTask = task;
    const loaded = await task.promise;
    if (task !== pdfLoadingTask) return;
    pdfDocument = loaded;
    await renderPdfPage(1);
  } catch {
    if (file === attachment) showPdfError();
  }
}

function updateAttachmentPreview() {
  resetPdfPreview();
  attachmentPreview.hidden = !attachment;
  updateHandoff();
  documentViewer.hidden = true;
  imageViewer.hidden = true;
  imageViewer.removeAttribute("src");
  if (videoViewer) {
    videoViewer.pause();
    videoViewer.hidden = true;
    videoViewer.removeAttribute("src");
    videoViewer.load();
  }
  if (!attachment) return;

  const isPdf = attachmentType === "application/pdf";
  attachmentPreview.querySelector("[data-attachment-name]").textContent = attachment.name;
  if (isPdf) {
    documentViewer.hidden = false;
    loadPdfPreview(attachment);
  } else if (attachmentType === "video/mp4") {
    videoViewer.hidden = false;
    videoViewer.src = attachmentUrl;
  } else {
    imageViewer.hidden = false;
    imageViewer.src = attachmentUrl;
    imageViewer.alt = attachment.name;
  }
  attachmentPreview.querySelector("[data-attachment-open]").href = attachmentUrl;
  const download = attachmentPreview.querySelector("[data-attachment-download]");
  download.href = attachmentUrl;
  download.download = attachment.name;
}

function updateHandoff() {
  const fileHandoff = testPanel.querySelector("[data-attachment-handoff]");
  if (!fileHandoff) return;
  fileHandoff.hidden = !attachment;
  if (attachment) {
    fileHandoff.querySelector("[data-pending-filename]").textContent = attachment.name;
    fileHandoff.querySelector("[data-pending-menu]").textContent = (
      attachmentType === "application/pdf" ? "+ → Documento" : "+ → Fotos e vídeos"
    );
  }
}

attachmentInput.addEventListener("change", () => {
  if (attachmentUrl) URL.revokeObjectURL(attachmentUrl);
  const file = attachmentInput.files[0];
  const extension = file?.name.match(/\.([^.]+)$/)?.[1].toLowerCase();
  attachmentType = mediaTypes.get(extension);
  attachmentError.hidden = !file || Boolean(attachmentType);
  attachmentInput.setCustomValidity(automatic && file && !attachmentType ? attachmentError.textContent.trim() : "");
  if (!automatic && file && !attachmentType) attachmentInput.value = "";
  attachment = attachmentType ? file : undefined;
  // Set the preview MIME type explicitly, including files from a picker that leaves it blank.
  attachmentUrl = attachment ? URL.createObjectURL(attachment.slice(0, attachment.size, attachmentType)) : "";
  updateAttachmentPreview();
});

testPanel.addEventListener("input", (event) => {
  if (automatic && event.target.matches('textarea[name="message"]')) {
    document.getElementById("whatsapp-message-preview").textContent = event.target.value;
  }
});

testPanel.addEventListener("click", async (event) => {
  if (event.target.closest("[data-remove-attachment]")) {
    if (submitting) return;
    attachmentInput.value = "";
    attachmentInput.dispatchEvent(new Event("change"));
  }
  if (event.target.closest("[data-copy-message]")) {
    const status = testPanel.querySelector("[data-copy-status]");
    const message = document.getElementById("whatsapp-message-preview");
    try {
      await navigator.clipboard.writeText(message.textContent);
      status.textContent = "Mensagem copiada.";
    } catch {
      status.textContent = "Selecione e copie o texto da prévia.";
    }
    status.hidden = false;
  }
});

previousPage.addEventListener("click", () => renderPdfPage(pageNumber - 1));
nextPage.addEventListener("click", () => renderPdfPage(pageNumber + 1));

// Keep the selected File and its preview when updating the panel after the request.
testPanel.addEventListener("submit", async (event) => {
  if (event.target.querySelector('[name="cancel_queue_item"]')) return;
  if (!automatic && !attachment && !submitting) return;
  event.preventDefault();
  if (submitting) return;
  submitting = true;
  const form = event.target;
  const body = new FormData(form);
  const controls = [...form.querySelectorAll('input:not([type="hidden"]):enabled, textarea:enabled, button:enabled')];
  const status = form.querySelector("[data-send-status]");
  const error = form.querySelector("[data-prepare-error]");
  const previousResult = form.querySelector("[data-send-result]");
  controls.forEach(control => { control.disabled = true; });
  if (status) status.hidden = false;
  if (previousResult) previousResult.hidden = true;
  error.hidden = true;
  try {
    const response = await fetch(form.action, {method: "POST", body});
    const result = new DOMParser().parseFromString(await response.text(), "text/html");
    const content = result.getElementById(testPanel.id);
    if (!response.ok || !content) throw new Error("Resposta indisponível");
    const next = document.importNode(content, true);
    next.querySelector("#whatsapp-test-attachment-field").replaceWith(attachmentField);
    next.querySelector("[data-attachment-preview]").replaceWith(attachmentPreview);
    testPanel.replaceChildren(...next.childNodes);
    updateHandoff();
    const focusTarget = testPanel.querySelector('[aria-invalid="true"], [data-send-result], [data-open-whatsapp]');
    focusTarget?.focus();
  } catch {
    error.hidden = false;
  } finally {
    controls.forEach(control => { control.disabled = false; });
    if (status) status.hidden = true;
    submitting = false;
  }
});
