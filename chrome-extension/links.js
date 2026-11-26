export function sourceUrl(value) {
  const url = new URL(value);
  if (!["https:", "http:"].includes(url.protocol) || url.username || url.password) {
    throw new Error("Informe um link público HTTP ou HTTPS.");
  }
  // Preserve Maps place identifiers and omit tracking or search parameters.
  const placeId = url.searchParams.get("query_place_id");
  const isGoogleMaps = /^(www\.)?google\.(com|com\.br)$/.test(url.hostname) && url.pathname.startsWith("/maps/");
  url.search = "";
  url.hash = "";
  if (isGoogleMaps && placeId) {
    url.searchParams.set("api", "1");
    url.searchParams.set("query", "estabelecimento");
    url.searchParams.set("query_place_id", placeId);
  }
  return url.href;
}

export function customerFormUrl(value, fields, source, official) {
  const panel = new URL(value);
  const local = ["localhost", "127.0.0.1", "[::1]"].includes(panel.hostname);
  if (!(panel.protocol === "https:" || (local && panel.protocol === "http:")) || panel.username || panel.password) {
    throw new Error("Use HTTPS para o painel ou HTTP em localhost.");
  }
  if (!fields.name.trim() || !fields.city.trim()) {
    throw new Error("Informe o nome comercial e o município.");
  }
  if (official && !source) {
    throw new Error("Informe o link do site oficial.");
  }
  const base = panel.pathname.replace(/\/+$/, "").replace(/\/admin$/, "");
  panel.pathname = base + "/admin/crm/customer/add/";
  panel.search = "";
  panel.hash = "";
  for (const key of ["name", "legal_name", "cnpj", "phone", "city", "state"]) {
    const text = fields[key].trim();
    if (text) panel.searchParams.set(key, key === "state" ? text.toUpperCase() : text);
  }
  panel.searchParams.set("relationship", "prospect");
  if (source) {
    const link = sourceUrl(source);
    panel.searchParams.set("notes", "Fonte da prospecção: " + link);
    if (official) panel.searchParams.set("website", link);
  }
  return panel.href;
}
