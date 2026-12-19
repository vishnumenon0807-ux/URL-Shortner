const STORAGE_KEY = "my-short-links";
const HOME_LIST_SIZE = 5;

const form = document.getElementById("shorten-form");
const urlInput = document.getElementById("url");
const codeInput = document.getElementById("custom-code");
const submitBtn = document.getElementById("submit-btn");
const errorEl = document.getElementById("error");
const resultEl = document.getElementById("result");
const tagEl = document.getElementById("tag");
const shortLinkEl = document.getElementById("short-link");
const resultLongEl = document.getElementById("result-long");
const copyBtn = document.getElementById("copy-btn");
const listEl = document.getElementById("links");
const emptyEl = document.getElementById("empty");
const footerEl = document.getElementById("sheet-footer");
const refreshBtn = document.getElementById("refresh-btn");

document.getElementById("host-prefix").textContent = location.host + "/";

// Signed in: the list comes from your account on the server.
// Signed out: the list is kept in this browser only (localStorage).
let signedIn = false;

// "https://www.amazon.in/x" -> "amazon.in/x", easier to read
function prettyUrl(url) {
  return url.replace(/^https?:\/\//, "").replace(/^www\./, "");
}

function loadSaved() {
  try {
    return JSON.parse(localStorage.getItem(STORAGE_KEY)) || [];
  } catch {
    return [];
  }
}

function saveAll(links) {
  try {
    localStorage.setItem(STORAGE_KEY, JSON.stringify(links.slice(0, 20)));
  } catch {
    /* storage full or blocked: the list just won't persist */
  }
}

function showError(message) {
  errorEl.textContent = message;
  errorEl.hidden = !message;
}

async function readError(res) {
  try {
    const data = await res.json();
    if (typeof data.detail === "string") return data.detail;
    if (Array.isArray(data.detail)) return data.detail[0]?.msg || "Invalid input.";
  } catch { /* not JSON */ }
  return `Something went wrong (${res.status}).`;
}

form.addEventListener("submit", async (event) => {
  event.preventDefault();
  showError("");
  submitBtn.disabled = true;
  submitBtn.textContent = "Shortening…";

  const body = { url: urlInput.value };
  if (codeInput.value.trim()) body.custom_code = codeInput.value.trim();

  try {
    const res = await fetch("/api/links", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      credentials: "same-origin",
      body: JSON.stringify(body),
    });
    if (!res.ok) {
      showError(await readError(res));
      return;
    }
    const link = await res.json();
    showResult(link);

    if (signedIn) {
      await refreshList();
    } else {
      const saved = loadSaved().filter((l) => l.code !== link.code);
      saved.unshift(link);
      saveAll(saved);
      renderList(saved);
    }
    form.reset();
  } catch {
    showError("Couldn't reach the server. Check that it's running, then try again.");
  } finally {
    submitBtn.disabled = false;
    submitBtn.textContent = "Shorten";
  }
});

function showResult(link) {
  shortLinkEl.href = link.short_url;
  shortLinkEl.textContent = prettyUrl(link.short_url);
  resultLongEl.textContent = "Opens " + prettyUrl(link.long_url);
  resultLongEl.title = link.long_url;
  copyBtn.textContent = "Copy link";
  resultEl.hidden = false;

  // Replay the pop each time a new tag appears
  tagEl.classList.remove("pop");
  void tagEl.offsetWidth;
  tagEl.classList.add("pop");
}

copyBtn.addEventListener("click", async () => {
  try {
    await navigator.clipboard.writeText(shortLinkEl.href);
    copyBtn.textContent = "Copied!";
  } catch {
    copyBtn.textContent = "Couldn't copy";
  }
  setTimeout(() => (copyBtn.textContent = "Copy link"), 1600);
});

function renderList(links) {
  listEl.replaceChildren();
  emptyEl.hidden = links.length > 0;

  for (const link of links) {
    const li = document.createElement("li");

    const top = document.createElement("div");
    top.className = "link-top";

    const a = document.createElement("a");
    a.href = link.short_url;
    a.target = "_blank";
    a.rel = "noopener";
    a.textContent = prettyUrl(link.short_url);

    const clicks = document.createElement("span");
    clicks.className = "clicks";
    clicks.textContent = `${link.clicks} click${link.clicks === 1 ? "" : "s"}`;

    top.append(a, clicks);

    const longUrl = document.createElement("p");
    longUrl.className = "long-url";
    longUrl.textContent = prettyUrl(link.long_url);
    longUrl.title = link.long_url;

    li.append(top, longUrl);
    listEl.append(li);
  }
}

function setFooter(text, href, linkText) {
  footerEl.replaceChildren();
  if (text) footerEl.append(text + " ");
  const a = document.createElement("a");
  a.href = href;
  a.textContent = linkText;
  footerEl.append(a);
  footerEl.hidden = false;
}

// Signed in: latest few links from the account.
async function refreshAccountList() {
  const res = await fetch("/api/me/links", { credentials: "same-origin" });
  if (!res.ok) return;
  const links = await res.json();
  renderList(links.slice(0, HOME_LIST_SIZE));
  if (links.length > HOME_LIST_SIZE) {
    setFooter(`Showing your ${HOME_LIST_SIZE} newest of ${links.length}.`, "/profile", "See all your links");
  } else if (links.length) {
    setFooter("", "/profile", "See all your links");
  } else {
    footerEl.hidden = true;
  }
}

// Signed out: fresh click counts for every link saved in this browser.
async function refreshBrowserList() {
  const saved = loadSaved();
  const updated = await Promise.all(
    saved.map(async (link) => {
      try {
        const res = await fetch(`/api/links/${encodeURIComponent(link.code)}`);
        return res.ok ? await res.json() : null; // null = deleted from server
      } catch {
        return link; // network error: keep old data
      }
    })
  );
  const kept = updated.filter(Boolean);
  saveAll(kept);
  renderList(kept);
}

function refreshList() {
  return signedIn ? refreshAccountList() : refreshBrowserList();
}

refreshBtn.addEventListener("click", refreshList);

window.shortyUser.then((user) => {
  signedIn = Boolean(user);
  if (signedIn) {
    emptyEl.textContent = "No links yet. Shorten one above and it'll be saved to your account.";
  } else {
    renderList(loadSaved());
    setFooter("Only this browser remembers these.", "/signup", "Sign up to keep your links on any device");
  }
  refreshList();
});
