// Handles both the sign-in and sign-up forms. Each form says which API to call
// in its data-endpoint attribute.

const authForm = document.querySelector(".auth-form");
const authError = authForm.querySelector(".error");
const authButton = authForm.querySelector("button[type=submit]");
const buttonLabel = authButton.textContent;

// Only follow ?next= if it's a path on this site, never another website.
function nextPage() {
  const next = new URLSearchParams(location.search).get("next");
  return next && next.startsWith("/") && !next.startsWith("//") ? next : "/profile";
}

// Already signed in? Skip this page. (The backend does this too, but in the
// Docker setup nginx serves this page directly, so check here as well.)
window.shortyUser.then((user) => {
  if (user) location.replace(nextPage());
});

// Messages for when Google sends you back here after something went wrong.
const GOOGLE_ERRORS = {
  google_cancelled: "Google sign-in was cancelled. You can try again or use your email.",
  google_expired: "That Google sign-in took too long. Try again.",
  google_unverified: "Your Google account's email isn't verified, so we can't use it to sign in.",
  google_failed: "Couldn't sign in with Google. Try again, or use your email.",
};

const errorCode = new URLSearchParams(location.search).get("error");
if (errorCode && GOOGLE_ERRORS[errorCode]) {
  authError.textContent = GOOGLE_ERRORS[errorCode];
  authError.hidden = false;
}

// Only show the Google button if the server has Google sign-in set up.
fetch("/api/auth/providers")
  .then((res) => (res.ok ? res.json() : {}))
  .then((providers) => {
    if (!providers.google) return;
    const btn = document.getElementById("google-btn");
    btn.href = "/api/auth/google/start?next=" + encodeURIComponent(nextPage());
    document.getElementById("google-block").hidden = false;
  })
  .catch(() => {});

authForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  authError.hidden = true;
  authButton.disabled = true;
  authButton.textContent = "One moment…";

  const body = Object.fromEntries(new FormData(authForm));

  try {
    const res = await fetch(authForm.dataset.endpoint, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      credentials: "same-origin",
      body: JSON.stringify(body),
    });
    if (res.ok) {
      location.href = nextPage();
      return;
    }
    let message = `Something went wrong (${res.status}).`;
    try {
      const data = await res.json();
      if (typeof data.detail === "string") message = data.detail;
      else if (Array.isArray(data.detail)) message = "Fill in every field.";
    } catch { /* not JSON */ }
    authError.textContent = message;
    authError.hidden = false;
  } catch {
    authError.textContent = "Couldn't reach the server. Check that it's running, then try again.";
    authError.hidden = false;
  } finally {
    authButton.disabled = false;
    authButton.textContent = buttonLabel;
  }
});
