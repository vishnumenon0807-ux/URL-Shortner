const listEl = document.getElementById("links");
const emptyEl = document.getElementById("empty");
const totalsEl = document.getElementById("totals");
const loadErrorEl = document.getElementById("load-error");

function prettyUrl(url) {
  return url.replace(/^https?:\/\//, "").replace(/^www\./, "");
}

function formatDate(iso) {
  return new Date(iso).toLocaleDateString("en-IN", { day: "numeric", month: "short", year: "numeric" });
}

function plural(n, word) {
  return `${n.toLocaleString("en-IN")} ${word}${n === 1 ? "" : "s"}`;
}

async function getJson(url) {
  const res = await fetch(url, { credentials: "same-origin" });
  if (res.status === 401) {
    location.href = "/signin?next=/profile";
    throw new Error("signed out");
  }
  if (!res.ok) throw new Error(`HTTP ${res.status}`);
  return res.json();
}

async function loadTotals() {
  const { links, clicks } = await getJson("/api/me/stats");
  totalsEl.textContent = links
    ? `${plural(links, "link")}, opened ${plural(clicks, "time")} in total.`
    : "";
}

function renderLinks(links) {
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
    clicks.textContent = plural(link.clicks, "click");
    top.append(a, clicks);

    const longUrl = document.createElement("p");
    longUrl.className = "long-url";
    longUrl.textContent = "Opens " + prettyUrl(link.long_url);
    longUrl.title = link.long_url;

    const bottom = document.createElement("div");
    bottom.className = "link-bottom";

    const made = document.createElement("span");
    made.className = "made";
    made.textContent = "Made " + formatDate(link.created_at);

    const actions = document.createElement("span");
    actions.className = "link-actions";

    const copyBtn = document.createElement("button");
    copyBtn.type = "button";
    copyBtn.className = "quiet";
    copyBtn.textContent = "Copy";
    copyBtn.addEventListener("click", async () => {
      try {
        await navigator.clipboard.writeText(link.short_url);
        copyBtn.textContent = "Copied!";
      } catch {
        copyBtn.textContent = "Couldn't copy";
      }
      setTimeout(() => (copyBtn.textContent = "Copy"), 1600);
    });

    const deleteBtn = document.createElement("button");
    deleteBtn.type = "button";
    deleteBtn.className = "quiet danger";
    deleteBtn.textContent = "Delete";
    deleteBtn.addEventListener("click", () => deleteLink(link, li));

    actions.append(copyBtn, deleteBtn);
    bottom.append(made, actions);

    li.append(top, longUrl, bottom);
    listEl.append(li);
  }
}

async function deleteLink(link, li) {
  const ok = confirm(`Delete ${prettyUrl(link.short_url)}?\n\nIt will stop working for anyone who has it.`);
  if (!ok) return;

  const res = await fetch(`/api/links/${encodeURIComponent(link.code)}`, {
    method: "DELETE",
    credentials: "same-origin",
  });
  if (res.ok || res.status === 404) {
    li.remove();
    emptyEl.hidden = listEl.children.length > 0;
    loadTotals().catch(() => {});
  } else {
    alert("Couldn't delete that link. Try again.");
  }
}

async function load() {
  const user = await window.shortyUser;
  if (!user) {
    location.href = "/signin?next=/profile";
    return;
  }
  document.getElementById("greeting").textContent = `Hi, ${user.name.split(" ")[0]}.`;
  const how = user.google_linked ? "Signed in with Google as" : "Signed in as";
  document.getElementById("account-line").textContent =
    `${how} ${user.email}. Member since ${formatDate(user.created_at)}.`;

  try {
    const [links] = await Promise.all([getJson("/api/me/links"), loadTotals()]);
    renderLinks(links);
  } catch (err) {
    if (err.message !== "signed out") {
      loadErrorEl.textContent = "Couldn't load your links. Refresh the page to try again.";
      loadErrorEl.hidden = false;
    }
  }
}

load();
