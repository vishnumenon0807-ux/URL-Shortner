// Shared by every page: fills the top bar depending on whether you're signed in.
// Other scripts can wait on window.shortyUser to get the user (or null).

window.shortyUser = fetch("/api/auth/me", { credentials: "same-origin" })
  .then((res) => (res.ok ? res.json() : null))
  .catch(() => null);

function navLink(href, text, className) {
  const a = document.createElement("a");
  a.href = href;
  a.textContent = text;
  if (className) a.className = className;
  return a;
}

async function logOut(event) {
  event.currentTarget.disabled = true;
  event.currentTarget.textContent = "Logging out…";
  try {
    await fetch("/api/auth/logout", { method: "POST", credentials: "same-origin" });
  } finally {
    location.href = "/";
  }
}

window.shortyUser.then((user) => {
  const nav = document.getElementById("nav");
  if (!nav) return;
  nav.replaceChildren();

  if (user) {
    const onProfile = location.pathname === "/profile";
    const yourLinks = navLink("/profile", "Your links", onProfile ? "nav-pill current" : "nav-pill");
    if (onProfile) yourLinks.setAttribute("aria-current", "page");
    nav.append(yourLinks);
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "nav-logout";
    btn.textContent = "Log out";
    btn.addEventListener("click", logOut);
    nav.append(btn);
  } else {
    nav.append(navLink("/signin", "Sign in"));
    nav.append(navLink("/signup", "Sign up", "nav-pill"));
  }
  nav.hidden = false;
});
