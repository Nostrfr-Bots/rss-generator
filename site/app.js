// Interface d'administration. Aucune donnée n'est écrite directement : chaque commande
// déclenche le workflow GitHub Actions, seul habilité à modifier les flux.

const API = "https://api.github.com";
const WORKFLOW = "rss.yml";
const POLL = 3000;                      // intervalle de vérification d'une commande (ms)
const TIMEOUT = 6 * 60 * 1000;
const RELOAD = 60 * 1000;

const $ = (id) => document.getElementById(id);
const wait = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

let token = "";                         // en mémoire uniquement, jamais enregistré
let repository = "";
let feeds = [];
const busy = new Map();                 // id du flux → opération en cours
const opened = new Set();

// --- GitHub ------------------------------------------------------------------

class ApiError extends Error {
  constructor(message, status) { super(message); this.status = status; }
}

async function github(path, options = {}) {
  let response;
  try {
    response = await fetch(API + path, {
      cache: "no-store",
      ...options,
      headers: {
        Accept: options.raw ? "application/vnd.github.raw+json" : "application/vnd.github+json",
        Authorization: `Bearer ${token}`,
        "X-GitHub-Api-Version": "2022-11-28",
      },
    });
  } catch {
    throw new ApiError("GitHub est injoignable. Vérifiez votre connexion internet.", 0);
  }
  if (!response.ok) {
    const limited = response.headers.get("x-ratelimit-remaining") === "0" || response.status === 429;
    const messages = {
      401: "Le jeton est invalide ou expiré.",
      403: limited ? "Limite de requêtes GitHub atteinte. Réessayez plus tard."
        : "Le jeton n'a pas la permission « Actions : lecture et écriture » sur ce dépôt.",
      404: "Ressource introuvable sur GitHub.",
      429: "Limite de requêtes GitHub atteinte. Réessayez plus tard.",
    };
    throw new ApiError(messages[response.status] ?? `GitHub a renvoyé une erreur (${response.status}).`, response.status);
  }
  const text = await response.text();
  return text ? JSON.parse(text) : null;
}

const readData = (path) => github(`/repos/${repository}/contents/${path}?ref=data`, { raw: true });

async function command(action, payload) {
  const id = crypto.randomUUID().replaceAll("-", "");
  try {
    await github(`/repos/${repository}/actions/workflows/${WORKFLOW}/dispatches`, {
      method: "POST",
      body: JSON.stringify({ ref: "main", inputs: { action, payload: JSON.stringify(payload), request_id: id } }),
    });
  } catch (error) {
    if (error.status === 404) error.message = "Le jeton n'a pas accès aux actions de ce dépôt.";
    throw error;
  }
  const deadline = Date.now() + TIMEOUT;
  for (let turn = 1; Date.now() < deadline; turn++) {
    await wait(POLL);
    try {
      const result = await readData(`results/${id}.json`);
      if (!result.ok) throw new ApiError(result.message, -1);
      return { id, data: result.data };
    } catch (error) {
      if (error.status !== 404 && error.status !== 0) throw error;
    }
    if (turn % 4 === 0 && await runFailed(id)) {
      throw new ApiError("Le traitement a échoué sur GitHub. Consultez l'onglet Actions du dépôt.", -1);
    }
  }
  throw new ApiError("GitHub n'a pas répondu à temps. La demande peut encore aboutir : vérifiez dans quelques minutes.", -1);
}

async function runFailed(id) {
  try {
    const { workflow_runs: runs } = await github(
      `/repos/${repository}/actions/workflows/${WORKFLOW}/runs?event=workflow_dispatch&per_page=20`);
    const run = runs.find((r) => r.display_title.includes(id));
    return run?.status === "completed" && run.conclusion !== "success";
  } catch {
    return false;
  }
}

// --- Affichage ---------------------------------------------------------------

function element(tag, properties = {}, ...children) {
  const node = Object.assign(document.createElement(tag), properties);
  node.append(...children);
  return node;
}

function link(url, text = url) {
  if (!/^https?:\/\//i.test(url)) return document.createTextNode(text);
  return element("a", { href: url, target: "_blank", rel: "noopener noreferrer", textContent: text });
}

function showError(node, message) {
  node.textContent = message ?? "";
  node.hidden = !message;
}

let toastTimer;
function toast(message, duration = 5000) {
  $("toast").textContent = message;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { $("toast").textContent = ""; }, duration);
}

const dateTime = (iso) => iso
  ? new Date(iso).toLocaleString("fr-FR", { dateStyle: "medium", timeStyle: "short" }) : "Jamais";

function shortTime(iso) {
  const date = new Date(iso);
  return date.toDateString() === new Date().toDateString()
    ? date.toLocaleTimeString("fr-FR", { hour: "2-digit", minute: "2-digit" })
    : date.toLocaleDateString("fr-FR", { day: "2-digit", month: "2-digit" });
}

const plural = (n, word) => `${n} ${word}${n > 1 ? "s" : ""}`;
const statusOf = (feed) => !feed.auto ? "Suspendu" : feed.state.last_result === "erreur" ? "En erreur" : "Actif";
const capitalize = (text) => text ? text[0].toUpperCase() + text.slice(1) : "Aucune exécution";

function renderFeeds() {
  const list = $("feeds");
  const focused = document.activeElement?.closest?.("#feeds li")?.dataset.id;
  const focusedLabel = document.activeElement?.textContent;
  if (!feeds.length) {
    list.replaceChildren(element("li", { className: "empty", textContent: "Aucun flux pour le moment. Créez-en un à partir de l'adresse d'une page web." }));
    return;
  }
  list.replaceChildren(...feeds.map(feedRow));
  if (focused) {
    const row = [...list.children].find((li) => li.dataset.id === focused);
    const target = [...(row?.querySelectorAll("button, summary") ?? [])].find((n) => n.textContent === focusedLabel);
    (target ?? row?.querySelector("summary"))?.focus({ preventScroll: true });
  }
}

function feedRow(feed) {
  const { state } = feed;
  const operation = busy.get(feed.id);
  const status = statusOf(feed);
  const late = state.next && new Date(state.next) < new Date();
  const lines = [
    ["Page source", link(feed.url)],
    ["Flux RSS public", link(feed.public_url)],
    ["Articles", `${state.count} sur ${feed.max_items} au maximum`],
    ["Fréquence", `Toutes les ${feed.interval} minutes`],
    ["Statut", status],
    ["Dernière actualisation réussie", dateTime(state.last_success)],
    ["Prochaine actualisation", feed.auto ? dateTime(state.next) + (late ? ", en attente de GitHub" : "") : "Aucune, flux suspendu"],
    ["Dernière exécution", capitalize(state.last_result) + (state.last_run ? `, ${dateTime(state.last_run)}` : "")],
  ];
  const details = element("details", { open: opened.has(feed.id), className: !feed.auto ? "off" : state.error ? "failed" : "" },
    element("summary", {},
      element("span", { className: "time", textContent: feed.auto ? shortTime(state.next) : "Arrêté" }),
      element("span", {},
        element("span", { className: "name", textContent: feed.name }),
        element("span", { className: "status", textContent: operation ?? `${status}, ${plural(state.count, "article")}` }))),
    element("div", { className: "body" },
      ...(state.error ? [element("p", { className: "error", textContent: state.error + (state.last_success ? " Le dernier flux valide reste en ligne." : "") })] : []),
      element("dl", {}, ...lines.flatMap(([term, value]) => [element("dt", { textContent: term }), element("dd", {}, value)])),
      element("div", { className: "actions" },
        button("Copier l'adresse RSS", () => copy(feed.public_url)),
        button("Actualiser", () => run(feed, "refresh", { id: feed.id }, "Actualisation en cours", "Flux actualisé."), operation),
        button("Modifier", () => openEditor(feed), operation),
        feed.auto
          ? button("Suspendre", () => run(feed, "update", { id: feed.id, auto: false }, "Suspension en cours", "Flux suspendu."), operation)
          : button("Réactiver", () => run(feed, "update", { id: feed.id, auto: true }, "Réactivation en cours", "Flux réactivé."), operation),
        button("Supprimer", () => confirmDelete(feed), operation, "danger"))));
  details.addEventListener("toggle", () => details.open ? opened.add(feed.id) : opened.delete(feed.id));
  const row = element("li", {}, details);
  row.dataset.id = feed.id;
  return row;
}

function button(label, onclick, disabled = false, className = "") {
  return element("button", { type: "button", textContent: label, onclick, disabled: Boolean(disabled), className });
}

async function copy(text) {
  try {
    await navigator.clipboard.writeText(text);
    toast("Adresse RSS copiée.");
  } catch {
    toast("Copie refusée par le navigateur. Maintenez le doigt sur l'adresse pour la copier.");
  }
}

async function loadFeeds() {
  try {
    feeds = (await readData("feeds.json")).feeds;
    showError($("dashboard-error"), "");
  } catch (error) {
    if (error.status === 401) return logout("Le jeton est invalide ou expiré.");
    showError($("dashboard-error"), error.status === 404
      ? "Les données ne sont pas encore créées. Lancez le workflow « Flux RSS » dans l'onglet Actions du dépôt."
      : error.message);
  }
  renderFeeds();
}

async function run(feed, action, payload, progress, success) {
  busy.set(feed.id, `${progress}, environ une minute`);
  renderFeeds();
  try {
    await command(action, payload);
    toast(success);
  } catch (error) {
    toast(error.message, 9000);
  } finally {
    busy.delete(feed.id);
    if (token) await loadFeeds();
  }
}

function confirmDelete(feed) {
  $("confirm-name").textContent = feed.name;
  $("confirm-no").onclick = () => $("confirm").close();
  $("confirm-yes").onclick = () => {
    $("confirm").close();
    run(feed, "delete", { id: feed.id }, "Suppression en cours", "Flux supprimé.");
  };
  $("confirm").showModal();
}

// --- Création et modification --------------------------------------------------

let editor = null;                      // { feed, step: "fields" | "preview", preview, working }

const slugify = (name) => name.replaceAll("œ", "oe").replaceAll("æ", "ae").normalize("NFKD").replace(/[\u0300-\u036f]/g, "")
  .toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-+|-+$/g, "").slice(0, 60).replace(/-+$/, "");

function openEditor(feed = null) {
  editor = { feed, step: "fields", preview: null, working: false };
  $("editor-title").textContent = feed ? "Modifier le flux" : "Créer un flux";
  $("f-url").value = feed?.url ?? "";
  $("f-name").value = feed?.name ?? "";
  $("f-interval").value = feed?.interval ?? 5;
  $("f-max").value = feed?.max_items ?? 100;
  $("f-auto").checked = feed?.auto ?? true;
  showError($("editor-error"), "");
  renderEditor();
  $("toast").textContent = "";
  $("editor").showModal();
}

const sourceChanged = () => !editor.feed || $("f-url").value.trim() !== editor.feed.url;

function renderEditor() {
  const { feed, step, working } = editor;
  const fields = step === "fields";
  $("fields").hidden = !fields;
  $("preview").hidden = fields;
  // À la création, les réglages apparaissent avec la validation : la première étape reste minimale.
  if (fields) $("fields").append($("settings")); else $("preview").append($("settings"));
  $("settings").hidden = fields && !feed;
  $("editor-step").textContent = feed
    ? (fields ? "" : "Vérifiez les articles de la nouvelle page source.")
    : (fields ? "Étape 1 sur 3 : page source et nom" : "Étape 2 sur 3 : vérification des articles");
  $("editor-step").hidden = !$("editor-step").textContent;
  $("editor-submit").textContent = fields ? (sourceChanged() ? "Prévisualiser les articles" : "Enregistrer")
    : (feed ? "Enregistrer" : "Publier le flux");
  $("editor-back").textContent = fields ? "Annuler" : "Retour";
  for (const control of $("editor-form").elements) control.disabled = working;
  const slug = slugify($("f-name").value);
  $("f-address").textContent = slug ? `Adresse publique : ${publicBase()}/feeds/${slug}.xml` : "";
  $("f-rename").hidden = !feed || !slug || slug === feed.slug;
}

function publicBase() {
  const [owner, name] = repository.split("/");
  return `https://${owner.toLowerCase()}.github.io/${name}`;
}

function editorValues() {
  const url = $("f-url").value.trim(), name = $("f-name").value.trim().replace(/\s+/g, " ");
  const interval = Number($("f-interval").value), max = Number($("f-max").value);
  const slug = slugify(name);
  const taken = feeds.find((f) => f.id !== editor.feed?.id && f.slug === slug);
  if (!url) throw new Error("Indiquez l'adresse de la page source.");
  if (!slug) throw new Error("Donnez au flux un nom contenant au moins une lettre ou un chiffre.");
  if (taken) throw new Error(`Le flux « ${taken.name} » utilise déjà cette adresse. Choisissez un autre nom.`);
  if (!Number.isInteger(interval) || interval < 5 || interval > 1440 || interval % 5) {
    throw new Error("La fréquence doit être un multiple de 5 minutes, entre 5 et 1440.");
  }
  if (!Number.isInteger(max) || max < 1 || max > 1000) throw new Error("Le nombre maximal d'articles doit être compris entre 1 et 1000.");
  return { url, name, interval, max_items: max, auto: $("f-auto").checked };
}

function renderPreview({ articles, source, native_url: native }) {
  const origin = source === "natif" ? "dans le flux RSS officiel de cette page" : "sur la page";
  $("preview-summary").replaceChildren(articles.length
    ? `${plural(articles.length, "article")} ${articles.length > 1 ? "détectés" : "détecté"} ${origin}.`
    : "La page source indique ne contenir aucun article pour le moment.");
  if (native) $("preview-summary").append(" ", link(native, "Voir ce flux"));
  $("preview-list").hidden = !articles.length;
  $("preview-list").replaceChildren(...articles.map((article) => {
    const facts = [article.date ? dateTime(article.date) : "Date absente, la première détection sera utilisée",
      article.author, ...article.categories].filter(Boolean).join(", ");
    return element("li", {},
      element("div", {}, link(article.url, article.title)),
      /^https:/i.test(article.image) ? element("img", { src: article.image, alt: "", loading: "lazy", referrerPolicy: "no-referrer" }) : element("span"),
      element("p", { textContent: facts }),
      ...(article.description ? [element("p", { textContent: article.description })] : []));
  }));
  $("preview-list").scrollTop = 0;
}

async function submitEditor() {
  if (editor.working) return;
  const session = editor;
  const { feed } = session;
  showError($("editor-error"), "");
  let values;
  try {
    values = editorValues();
  } catch (error) {
    return showError($("editor-error"), error.message);
  }
  const previewing = session.step === "fields" && sourceChanged();
  session.working = true;
  $("editor-progress").textContent = previewing ? "Analyse de la page par GitHub, environ une minute"
    : feed ? "Enregistrement en cours, environ une minute" : "Étape 3 sur 3 : publication en cours, environ une minute";
  $("editor-progress").hidden = false;
  renderEditor();
  try {
    if (previewing) {
      const { id, data } = await command("preview", { id: feed?.id, url: values.url, name: values.name });
      session.preview = { id, url: data.url };
      session.step = "preview";
      renderPreview(data);
    } else {
      const payload = { ...values, id: feed?.id, preview_id: session.preview?.id };
      if (session.step === "preview") payload.url = session.preview.url;
      const { data } = await command(feed ? "update" : "create", payload);
      opened.add(data.id);
      $("editor").close();
      toast(feed ? "Modifications enregistrées. Elles seront en ligne dans une minute environ."
        : "Flux créé. Son adresse RSS sera active dans une minute environ.", 8000);
      await loadFeeds();
    }
  } catch (error) {
    showError($("editor-error"), error.message);
  } finally {
    session.working = false;
    $("editor-progress").hidden = true;
    renderEditor();
  }
}

// --- Connexion -----------------------------------------------------------------

async function login() {
  const [owner, name] = repository.split("/");
  const submit = $("login-form").querySelector("button");
  showError($("login-form").querySelector(".error"), "");
  token = $("token").value.trim();
  submit.disabled = true;
  try {
    if (!/^[\w-]+$/.test(token)) throw new Error("Ce texte n'est pas un jeton GitHub.");
    const user = await github("/user");
    if (user.login.toLowerCase() !== owner.toLowerCase()) {
      throw new Error(`Ce jeton appartient à ${user.login}. Seul ${owner} peut administrer ${name}.`);
    }
    $("token").value = "";
    $("login").hidden = true;
    $("dashboard").hidden = $("logout").hidden = false;
    await loadFeeds();
  } catch (error) {
    token = "";
    showError($("login-form").querySelector(".error"), error.message);
  } finally {
    submit.disabled = false;
  }
}

function logout(message = "") {
  token = "";
  feeds = [];
  $("feeds").replaceChildren();
  for (const dialog of document.querySelectorAll("dialog[open]")) dialog.close();
  $("dashboard").hidden = $("logout").hidden = true;
  $("login").hidden = false;
  showError($("login-form").querySelector(".error"), message);
}

async function start() {
  $("login").hidden = false;
  try {
    repository = (await (await fetch("repo.json", { cache: "no-store" })).json()).repository;
  } catch {
    return showError($("login-form").querySelector(".error"), "Le site est incomplet : relancez le workflow « Flux RSS » sur GitHub.");
  }
  const [owner, name] = repository.split("/");
  $("login-repo").textContent = repository;
  $("login-user").value = owner;
  $("token-link").href = "https://github.com/settings/personal-access-tokens/new?" + new URLSearchParams({
    name: `Administration ${name}`.slice(0, 40), description: `Interface d'administration de ${repository}`,
    target_name: owner, expires_in: "366", actions: "write",
  });
}

$("login-form").addEventListener("submit", (event) => { event.preventDefault(); login(); });
$("logout").addEventListener("click", () => logout());
$("new-feed").addEventListener("click", () => openEditor());
$("editor-form").addEventListener("submit", (event) => { event.preventDefault(); submitEditor(); });
$("editor-form").addEventListener("input", () => { showError($("editor-error"), ""); renderEditor(); });
$("editor-back").addEventListener("click", () => {
  if (editor.step === "fields") return $("editor").close();
  editor.step = "fields";
  editor.preview = null;
  showError($("editor-error"), "");
  renderEditor();
});
$("editor").addEventListener("cancel", (event) => { if (editor.working) event.preventDefault(); });
setInterval(() => { if (token && !document.hidden && !busy.size && !document.querySelector("dialog[open]")) loadFeeds(); }, RELOAD);
document.addEventListener("visibilitychange", () => { if (token && !document.hidden && !busy.size) loadFeeds(); });

start();
