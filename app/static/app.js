/*
  app.js - behaviour for the Reading List web page.

  Everything goes through the same REST API as any other client:
    POST /api/auth/register, /api/auth/login, /api/auth/logout
    GET  /api/search?q=...           (Open Library, the external service)
    GET/POST /api/books, PUT/DELETE /api/books/<id>

  Reading: books Open Library marks as public domain carry Internet Archive
  IDs (ia_ids). "Read" opens https://archive.org/embed/<id> in a panel.

  Security notes:
    - The session token is kept in sessionStorage (cleared when the tab closes).
    - Text from the API is always inserted with textContent, never innerHTML,
      so a book title or note can't inject code into the page.
*/
"use strict";

const $ = (sel, root = document) => root.querySelector(sel);
const STATUS_LABEL = { want_to_read: "Want to read", reading: "Reading", finished: "Finished" };

const state = {
  token: sessionStorage.getItem("token"),
  user: JSON.parse(sessionStorage.getItem("user") || "null"),
  books: [],
  filter: "all",
  mode: "signin",
};

/* ---------------------------------------------------------------- API --- */

// Calls the API, shows the result in the footer trace, returns {status, data}.
async function api(method, path, body) {
  const headers = { "Content-Type": "application/json" };
  if (state.token) headers.Authorization = `Bearer ${state.token}`;
  let res;
  try {
    res = await fetch(path, { method, headers, body: body ? JSON.stringify(body) : undefined });
  } catch {
    trace(method, path, 0, "network error", "");
    throw new Error("Can't reach the server. Check your connection and try again.");
  }
  const data = await res.json().catch(() => ({}));
  trace(method, path, res.status, res.statusText, res.headers.get("X-Served-By") || "");
  if (res.status === 401 && state.token && !path.startsWith("/api/auth/login")) {
    signOutLocally();
    toast("Your session has ended. Sign in again.");
  }
  return { status: res.status, ok: res.ok, data };
}

// Footer line: "PUT /api/books/… → 200 OK, answered by pod readinglist-api-…"
function trace(method, path, status, text, pod) {
  const el = $("#trace-text");
  el.textContent = "";
  const shortPath = path.replace(/[0-9a-f]{32}/, (id) => id.slice(0, 6) + "…");
  el.append(`Last request: ${method} ${shortPath}  →  `);
  const code = document.createElement("span");
  code.className = status >= 200 && status < 400 ? "ok" : "err";
  code.textContent = `${status} ${text || ""}`.trim();
  el.append(code);
  if (pod) el.append(`, answered by pod ${pod}`);
}

let toastTimer;
function toast(message) {
  const el = $("#toast");
  el.textContent = message;
  el.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => (el.hidden = true), 4000);
}

/* --------------------------------------------------------------- Auth --- */

function setMode(mode) {
  state.mode = mode;
  const reg = mode === "register";
  $("#tab-signin").setAttribute("aria-selected", String(!reg));
  $("#tab-register").setAttribute("aria-selected", String(reg));
  $("#name-field").hidden = !reg;
  $("#pw-hint").hidden = !reg;
  $("#auth-title").textContent = reg ? "Create account" : "Sign in";
  $("#auth-submit").textContent = reg ? "Create account" : "Sign in";
  $("#auth-form [name=password]").autocomplete = reg ? "new-password" : "current-password";
  $("#auth-error").textContent = "";
}

async function submitAuth(e) {
  e.preventDefault();
  const form = e.target;
  const email = form.email.value.trim();
  const password = form.password.value;
  const err = $("#auth-error");
  err.textContent = "";
  const btn = $("#auth-submit");
  btn.disabled = true;
  try {
    if (state.mode === "register") {
      const r = await api("POST", "/api/auth/register", { email, password, name: form.name.value.trim() });
      if (!r.ok) { err.textContent = r.data.message || "Couldn't create the account."; return; }
    }
    const r = await api("POST", "/api/auth/login", { email, password });
    if (!r.ok) { err.textContent = r.data.message || "Couldn't sign in."; return; }
    state.token = r.data.token;
    state.user = r.data.user;
    sessionStorage.setItem("token", state.token);
    sessionStorage.setItem("user", JSON.stringify(state.user));
    form.reset();
    showApp();
  } catch (ex) {
    err.textContent = ex.message;
  } finally {
    btn.disabled = false;
  }
}

function signOutLocally() {
  closeReader();
  state.token = null;
  state.user = null;
  state.books = [];
  sessionStorage.clear();
  $("#app-view").hidden = true;
  $("#auth-view").hidden = false;
  setMode("signin");
}

async function signOut() {
  await api("POST", "/api/auth/logout").catch(() => {});
  signOutLocally();
}

/* ------------------------------------------------------------- Search --- */

async function search(e) {
  e.preventDefault();
  const q = $("#q").value.trim();
  const list = $("#results");
  if (!q) return;
  list.textContent = "";
  list.append(msgItem("Searching Open Library…"));
  try {
    const r = await api("GET", `/api/search?q=${encodeURIComponent(q)}`);
    list.textContent = "";
    if (!r.ok) { list.append(msgItem(r.data.message || "Search isn't available right now.")); return; }
    if (!r.data.results.length) { list.append(msgItem(`No books found for "${q}". Try fewer words.`)); return; }
    for (const book of r.data.results) list.append(resultItem(book));
  } catch (ex) {
    list.textContent = "";
    list.append(msgItem(ex.message));
  }
}

function msgItem(text) {
  const li = document.createElement("li");
  li.className = "finder-note";
  li.textContent = text;
  return li;
}

function resultItem(book) {
  const li = document.createElement("li");
  li.className = "result";
  if (book.cover_url) {
    const img = document.createElement("img");
    img.src = book.cover_url; img.alt = ""; img.loading = "lazy";
    li.append(img);
  } else {
    const blank = document.createElement("div");
    blank.className = "thumb-blank";
    li.append(blank);
  }
  const text = document.createElement("div");
  const t = document.createElement("div"); t.className = "result-title"; t.textContent = book.title;
  const m = document.createElement("div"); m.className = "result-meta";
  m.textContent = [book.author, book.year].filter(Boolean).join(", ");
  text.append(t, m);
  if (book.readable) {
    const tag = document.createElement("span");
    tag.className = "result-free";
    tag.textContent = "Free to read";
    text.append(tag);
  }
  const add = document.createElement("button");
  add.type = "button"; add.className = "btn btn-small"; add.textContent = "Add";
  add.addEventListener("click", () => addBook(book.title, add));
  li.append(text, add);
  return li;
}

/* -------------------------------------------------------------- Books --- */

async function loadBooks() {
  const r = await api("GET", "/api/books");
  if (r.ok) { state.books = r.data; renderShelf(); }
}

async function addBook(title, btn) {
  btn.disabled = true;
  const r = await api("POST", "/api/books", { title });
  btn.disabled = false;
  if (!r.ok) { toast(r.data.message || "Couldn't add the book."); return; }
  state.books.unshift(r.data);
  btn.textContent = "Added";
  toast(r.data.warning ? `Added "${r.data.title}". ${r.data.warning}.` : `Added "${r.data.title}".`);
  renderShelf(r.data.id);
}

async function updateBook(id, changes) {
  const r = await api("PUT", `/api/books/${id}`, changes);
  if (!r.ok) { toast(r.data.message || "Couldn't save the change."); await loadBooks(); return false; }
  const i = state.books.findIndex((b) => b.id === id);
  if (i >= 0) state.books[i] = r.data;
  return true;
}

async function removeBook(id, title) {
  const r = await api("DELETE", `/api/books/${id}`);
  if (!r.ok) { toast(r.data.message || "Couldn't remove the book."); return; }
  state.books = state.books.filter((b) => b.id !== id);
  toast(`Removed "${title}".`);
  renderShelf();
}

function renderShelf(freshId) {
  const counts = { all: state.books.length, want_to_read: 0, reading: 0, finished: 0 };
  for (const b of state.books) counts[b.status]++;
  for (const k in counts) $(`#c-${k}`).textContent = counts[k];

  const shown = state.filter === "all" ? state.books : state.books.filter((b) => b.status === state.filter);
  const shelf = $("#shelf");
  shelf.textContent = "";
  const empty = $("#empty");
  empty.hidden = shown.length > 0;
  if (!shown.length) {
    empty.textContent = state.books.length
      ? `Nothing in "${STATUS_LABEL[state.filter]}" yet.`
      : "Your shelf is empty. Search for a book on the left to add it.";
  }
  for (const book of shown) shelf.append(bookItem(book, book.id === freshId));
}

function bookItem(book, fresh) {
  const li = $("#book-tpl").content.firstElementChild.cloneNode(true);
  if (fresh) li.classList.add("fresh");

  const cover = $(".cover", li);
  const img = $("img", cover);
  $(".cover-fallback", cover).textContent = book.title;
  if (book.cover_url) {
    img.src = book.cover_url;
    img.alt = `Cover of ${book.title}`;
    img.addEventListener("error", () => cover.classList.add("no-image"));
  } else {
    cover.classList.add("no-image");
  }

  $(".book-title", li).textContent = book.title;
  const meta = [book.author, book.year, book.pages ? `${book.pages} pages` : null].filter(Boolean);
  $(".book-meta", li).textContent = meta.join(", ");

  // Read (public-domain scans) and a link to the book's Open Library page.
  const ids = Array.isArray(book.ia_ids) ? book.ia_ids : [];
  if (book.readable && ids.length) {
    $(".free-tag", li).hidden = false;
    const read = $(".read", li);
    read.hidden = false;
    read.setAttribute("aria-label", `Read ${book.title}`);
    read.addEventListener("click", () => openReader(book, 0));
  }
  if (/^\/works\/OL\d+W$/.test(book.openlibrary_id || "")) {
    const link = $(".ol-link", li);
    link.href = `https://openlibrary.org${book.openlibrary_id}`;
    link.hidden = false;
  }

  const status = $(".status", li);
  status.value = book.status;
  status.setAttribute("aria-label", `Status of ${book.title}`);
  status.addEventListener("change", async () => {
    if (await updateBook(book.id, { status: status.value })) {
      toast(`Moved "${book.title}" to ${STATUS_LABEL[status.value]}.`);
      renderShelf();
    }
  });

  const stars = $(".stars", li);
  for (let n = 1; n <= 5; n++) {
    const s = document.createElement("button");
    s.type = "button";
    s.textContent = "★";
    s.setAttribute("role", "radio");
    s.setAttribute("aria-label", `${n} star${n > 1 ? "s" : ""}`);
    s.setAttribute("aria-checked", String(book.rating === n));
    if (book.rating && n <= book.rating) s.classList.add("on");
    // Clicking the current rating again clears it.
    s.addEventListener("click", async () => {
      const rating = book.rating === n ? null : n;
      if (await updateBook(book.id, { rating })) {
        book.rating = rating;
        [...stars.children].forEach((el, i) => {
          el.classList.toggle("on", rating !== null && i < rating);
          el.setAttribute("aria-checked", String(rating === i + 1));
        });
      }
    });
    stars.append(s);
  }

  const notes = $("textarea", li);
  notes.value = book.notes || "";
  const summary = $(".notes summary", li);
  const label = () => (summary.textContent = book.notes ? "Notes" : "Add notes");
  label();
  $(".save-notes", li).addEventListener("click", async () => {
    if (await updateBook(book.id, { notes: notes.value })) {
      book.notes = notes.value;
      label();
      $(".notes", li).open = false;
      toast("Notes saved.");
    }
  });

  const remove = $(".remove", li);
  remove.addEventListener("click", () => {
    if (remove.dataset.confirm) { removeBook(book.id, book.title); return; }
    remove.dataset.confirm = "1";
    remove.textContent = "Click again to remove";
    setTimeout(() => { delete remove.dataset.confirm; remove.textContent = "Remove"; }, 3000);
  });
  return li;
}

/* ------------------------------------------------------------- Reader --- */

const reader = { book: null, index: 0 };

function openReader(book, index) {
  reader.book = book;
  reader.index = index;
  const ids = book.ia_ids;
  const id = ids[index];
  $("#reader-title").textContent = book.title;
  const copy = ids.length > 1 ? `Copy ${index + 1} of ${ids.length}` : null;
  $("#reader-meta").textContent = [book.author, book.year, copy].filter(Boolean).join(", ");
  $("#reader-frame").src = `https://archive.org/embed/${encodeURIComponent(id)}`;
  $("#reader-ia").href = `https://archive.org/details/${encodeURIComponent(id)}`;
  $("#reader-next").hidden = ids.length < 2;
  const dlg = $("#reader");
  if (!dlg.open) dlg.showModal();
  // Put "now reading" in the footer to show where the book comes from.
  const el = $("#trace-text");
  el.textContent = `Reading "${book.title}" from the Internet Archive (archive.org/embed/${id})`;
}

function closeReader() {
  const dlg = $("#reader");
  $("#reader-frame").removeAttribute("src");   // stop loading the book
  if (dlg.open) dlg.close();
}

/* ---------------------------------------------------------------- Boot --- */

function showApp() {
  $("#auth-view").hidden = true;
  $("#app-view").hidden = false;
  $("#who").textContent = state.user ? (state.user.name || state.user.email) : "";
  loadBooks();
}

document.addEventListener("DOMContentLoaded", () => {
  $("#tab-signin").addEventListener("click", () => setMode("signin"));
  $("#tab-register").addEventListener("click", () => setMode("register"));
  $("#auth-form").addEventListener("submit", submitAuth);
  $("#signout").addEventListener("click", signOut);
  $("#search-form").addEventListener("submit", search);
  $("#reader-close").addEventListener("click", closeReader);
  $("#reader").addEventListener("close", () => $("#reader-frame").removeAttribute("src"));
  $("#reader-next").addEventListener("click", () => {
    const n = reader.book.ia_ids.length;
    openReader(reader.book, (reader.index + 1) % n);
  });
  document.querySelectorAll(".filters button").forEach((btn) =>
    btn.addEventListener("click", () => {
      state.filter = btn.dataset.filter;
      document.querySelectorAll(".filters button").forEach((b) =>
        b.setAttribute("aria-pressed", String(b === btn)));
      renderShelf();
    }));
  if (state.token) showApp(); else { $("#auth-view").hidden = false; setMode("signin"); }
});
