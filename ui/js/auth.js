/** Password login with an HttpOnly server session; no password or authentication cookie is stored in JavaScript. */
(function () {
  let state = null;
  let pending = null;

  /** Open the sign-in dialog and resolve only after the server verifies the credentials. */
  function promptLogin(note) {
    return new Promise((resolve) => {
      const overlay = document.createElement('div');
      overlay.dataset.testid = 'auth-dialog';
      overlay.style.cssText = 'position:fixed;inset:0;z-index:10000;background:#eef2f7;display:grid;place-items:center;padding:24px';
      overlay.innerHTML = '<form style="background:white;padding:32px;border:1px solid #ccd5df;border-radius:12px;max-width:420px;width:100%">'
        + '<h1 style="font-size:24px">Sign in to LabelLens</h1><p>Use your professional workspace account.</p>'
        + '<label style="display:block;margin-top:20px">User ID<input data-testid="auth-user" name="username" autocomplete="username" required maxlength="128" style="display:block;width:100%;padding:10px"></label>'
        + '<label style="display:block;margin-top:16px">Password<input data-testid="auth-password" name="password" type="password" autocomplete="current-password" required maxlength="256" style="display:block;width:100%;padding:10px"></label>'
        + '<p data-testid="auth-error" role="alert" style="color:#9c2b16"></p>'
        + '<button data-testid="auth-submit" type="submit" style="padding:12px 24px;margin-top:12px">Sign in</button>'
        + '<p style="font-size:13px">Need access? Contact your workspace administrator.</p></form>';
      document.body.appendChild(overlay);
      const form = overlay.querySelector('form');
      const error = overlay.querySelector('[data-testid="auth-error"]');
      error.textContent = note || '';
      form.addEventListener('submit', async (event) => {
        event.preventDefault();
        const button = form.querySelector('button');
        button.disabled = true;
        error.textContent = '';
        try {
          const response = await fetch('/auth/login', {
            method: 'POST', credentials: 'same-origin', headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ user_id: form.elements.username.value, password: form.elements.password.value }),
          });
          const body = await response.json();
          if (!response.ok) throw new Error(body.message || 'Sign-in failed.');
          form.reset(); overlay.remove();
          state = body;
          addLogout();
          resolve(state);
        } catch (e) { error.textContent = e.message; }
        finally { button.disabled = false; }
      });
      form.elements.username.focus();
    });
  }

  /** Add an explicit server-side session revocation control to either professional page. */
  function addLogout() {
    if (state.mode !== 'secure' || document.querySelector('[data-testid="auth-logout"]')) return;
    const button = document.createElement('button');
    button.type = 'button'; button.textContent = 'Sign out'; button.dataset.testid = 'auth-logout';
    button.className = 'btn small';
    const host = document.querySelector('.pro-top-row')
      || document.querySelector('#headerUserBadge')?.parentElement || document.body;
    host.appendChild(button);
    button.addEventListener('click', async () => {
      button.disabled = true;
      try {
        const response = await fetch('/auth/logout', { method: 'POST', credentials: 'same-origin', headers: headers() });
        if (!response.ok && response.status !== 401) throw new Error('Sign-out failed. Please try again.');
        location.reload();
      } catch (e) { button.textContent = e.message; button.disabled = false; }
    });
  }

  /** Wait for a verified session; the server alone selects secure or explicit demo mode. */
  function ready() {
    if (!pending) pending = (async () => {
      try {
        const response = await fetch('/auth/session', { cache: 'no-store', credentials: 'same-origin' });
        if (!response.ok) throw new Error('Cannot check your session. Try signing in again.');
        state = await response.json();
        if (state.mode === 'demo' || state.authenticated) { addLogout(); return state; }
        return promptLogin();
      } catch (e) { return promptLogin(e.message); }
    })();
    return pending;
  }

  /** Return only a CSRF header; the browser manages its inaccessible authentication cookie. */
  function headers() { return state && state.csrf_token ? { 'X-CSRF-Token': state.csrf_token } : {}; }

  /** Reauthenticate an expired session and reload so the visible role matches the new verified account. */
  function expired() {
    if (document.querySelector('[data-testid="auth-dialog"]')) return;
    pending = promptLogin('Your session expired. Sign in again.').then(() => location.reload());
  }
  window.LabelLensAuth = { ready, headers, expired, mode: () => state && state.mode };
})();
