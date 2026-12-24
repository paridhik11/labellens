/**
 * ui/js/professional-app.js
 * Application controller for LabelLens Professional Workspace.
 * 
 * Hard rules:
 * - Professional device workspace only (21 CFR 801, 820, 830).
 * - Must not import or reference any public module.
 * - All data loading through data.js.
 * - No em dashes.
 */

(function() {
  let activeScreen = 'D4 Inspect';

  async function init() {
    const auth = window.LabelLensData.CONFIG.mode === 'api' ? window.LabelLensAuth : null;
    const session = auth ? await auth.ready() : null;
    if (session && session.mode === 'secure') {
      window.LabelLensData.CONFIG.currentUserHeader = session.user.user_id;
    }
    setupNav();
    setupUserSwitch();
    setupScreenListeners();
    loadCurrentUser();
    switchProfessionalScreen(activeScreen);
  }

  async function loadCurrentUser() {
    try {
      if (window.LabelLensData) {
        const userPayload = await window.LabelLensData.loadScreen('all professional', 'success', {
          file: 'professional/session/me.json'
        });
        const user = userPayload.data || {};
        const badge = document.getElementById('headerUserBadge');
        if (badge && user.name) {
          const initials = user.name.split(' ').map(n => n[0]).join('').toUpperCase();
          badge.innerHTML = `
            <div class="user-avatar">${window.LabelLensData.escapeHtml(initials)}</div>
            <div class="text-xs">
              <span class="font-semibold" style="display: block;">${window.LabelLensData.escapeHtml(user.name)}</span>
              <span class="text-muted">${window.LabelLensData.escapeHtml(user.role || 'editor')}</span>
            </div>
          `;
        }
      }
    } catch (e) {
      console.warn('Could not load user session:', e);
    }
  }

  /** api mode: choose which demo user acts (X-User-Id). Approval needs a reviewer, never the author of the change. */
  function setupUserSwitch() {
    if (window.LabelLensAuth && window.LabelLensAuth.mode() === 'secure') return;
    const D = window.LabelLensData;
    if (!D || D.CONFIG.mode !== 'api') return;
    const badge = document.getElementById('headerUserBadge');
    if (!badge || document.getElementById('demoUserSelect')) return;
    const sel = document.createElement('select');
    sel.id = 'demoUserSelect';
    sel.setAttribute('data-testid', 'user-select');
    sel.title = 'Demo user sent as X-User-Id';
    sel.style.cssText = 'margin-right:10px;font-size:0.75rem;padding:2px 6px;border:1px solid var(--color-border);border-radius:6px;';
    [['usr_demo_editor', 'Editor'], ['usr_demo_reviewer', 'Reviewer'], ['usr_demo_admin', 'Admin']].forEach(([id, label]) => {
      const o = document.createElement('option');
      o.value = id; o.textContent = label;
      if (id === D.CONFIG.currentUserHeader) o.selected = true;
      sel.appendChild(o);
    });
    sel.addEventListener('change', async () => {
      D.CONFIG.currentUserHeader = sel.value;
      await loadCurrentUser();
      const acting = document.getElementById('d7Acting');
      if (acting) acting.textContent = sel.value;
    });
    badge.parentElement.insertBefore(sel, badge);
  }

  function setupNav() {
    const sidebarLinks = document.querySelectorAll('.sidebar-link[data-screen]');
    sidebarLinks.forEach(link => {
      link.addEventListener('click', (e) => {
        e.preventDefault();
        const screen = link.dataset.screen;
        switchProfessionalScreen(screen);
      });
    });
  }

  function setupScreenListeners() {
    // Listen for mock state changes dispatched by state-switcher.js
    window.addEventListener('labellens:state-changed', (e) => {
      const { screen, state, meta, data } = e.detail;
      renderProfessionalPayload(screen, state, meta, data);
    });

    // Listen for screen switch initiated from dev state switcher or internal action
    window.addEventListener('labellens:screen-navigated', (e) => {
      const screen = e.detail.screen;
      const state = e.detail.state || null;
      if (screen && screen.startsWith('D')) {
        switchProfessionalScreen(screen, state);
      }
    });
  }

  function switchProfessionalScreen(screenName, initialState = null) {
    activeScreen = screenName;

    // Update sidebar active link
    const sidebarLinks = document.querySelectorAll('.sidebar-link[data-screen]');
    sidebarLinks.forEach(link => {
      link.classList.toggle('active', link.dataset.screen === screenName);
    });

    // Notify state switcher to adapt its states for this screen
    if (window.LabelLensStateSwitcher) {
      if (window.LabelLensStateSwitcher.getCurrentScreen() !== screenName || initialState) {
        window.LabelLensStateSwitcher.setScreen(screenName, initialState);
      }
    } else {
      window.dispatchEvent(new CustomEvent('labellens:screen-changed', {
        detail: { screen: screenName, state: initialState }
      }));
    }
  }

  function renderProfessionalPayload(screen, state, meta, data) {
    const container = document.getElementById('professionalDynamicContent');
    if (!container) return;

    const renderers = window.LabelLensRenderers || {};
    const renderer = renderers[screen] || renderers[screen.split(' ')[0]];

    if (typeof renderer === 'function') {
      renderer(container, state, meta, data);
    } else {
      console.warn('No professional renderer found for screen:', screen);
      container.innerHTML = `
        <div class="card" style="text-align: center; padding: 32px;">
          <h3>${window.LabelLensData ? window.LabelLensData.escapeHtml(screen) : screen}</h3>
          <p class="text-muted text-sm">Renderer not loaded for this screen.</p>
        </div>
      `;
    }
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init);
  } else {
    init();
  }
})();
