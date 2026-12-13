/* 应用外壳：登录校验、顶部导航、哈希路由 */
(function () {
  const NAV = [
    { key: "apps", label: "大模型应用", path: "#/apps" },
    { key: "dev", label: "大模型开发平台", path: "#/dev" },
    { key: "classroom", label: "课堂平台", path: "#/classroom" },
    { key: "competition", label: "竞赛报名系统", path: "#/competition" },
    { key: "admin", label: "管理系统", path: "#/admin" },
  ];

  const ICONS = {
    user: '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><circle cx="12" cy="8" r="4"/><path d="M4 21c0-4 3.6-7 8-7s8 3 8 7"/></svg>',
    monitor:
      '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><rect x="2" y="4" width="20" height="14" rx="2"/><path d="M8 21h8M12 18v3"/></svg>',
    cloud:
      '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><path d="M7 18a4 4 0 0 1 0-8 5.5 5.5 0 0 1 10.4 1A3.5 3.5 0 0 1 17 18H7z"/></svg>',
    book: '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><path d="M4 5.5A2.5 2.5 0 0 1 6.5 3H20v15H6.5A2.5 2.5 0 0 0 4 20.5z"/><path d="M4 5.5v15"/></svg>',
    clock:
      '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><circle cx="12" cy="12" r="9"/><path d="M12 7.5V12l3 2"/></svg>',
    search:
      '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><circle cx="11" cy="11" r="7"/><path d="M16.5 16.5 21 21"/></svg>',
  };

  window.ICONS = ICONS;

  const state = {
    user: Auth.user,
    activeKey: "apps",
    cleanups: [],
  };

  window.AppState = state;

  function currentKey() {
    const hash = window.location.hash.replace(/^#\/?/, "");
    const seg = hash.split("/")[0] || "apps";
    return seg;
  }

  function renderHeader(key) {
    const nav = NAV.map(
      (item) =>
        `<a class="nav-item ${item.key === key ? "active" : ""}" href="${item.path}">${item.label}</a>`
    ).join("");

    const isAdmin = key === "admin";
    const right = isAdmin
      ? '<button class="btn btn-primary" id="logout-btn" style="height:40px;padding:0 26px;font-size:15px">退出</button>'
      : `<div class="user-chip" title="当前登录账号">
           <span class="avatar">${escapeHtml((state.user?.name || state.user?.username || "U").slice(0, 1))}</span>
           <span class="user-name">${escapeHtml(state.user?.username || "")}</span>
         </div>`;

    return `
      <header class="app-header">
        <div class="brand" id="brand-home">
          <img src="/static/img/logo.svg" alt="logo" width="32" height="32" />
          <span class="brand-text">大模型教学平台</span>
        </div>
        <nav class="nav">${nav}</nav>
        <div class="header-right">${right}</div>
      </header>`;
  }

  function bindHeader() {
    document.getElementById("brand-home")?.addEventListener("click", () => {
      window.location.hash = "#/apps";
    });
    document.getElementById("logout-btn")?.addEventListener("click", async () => {
      try {
        await api.logout();
      } catch (e) {
        /* 忽略退出失败 */
      }
      Auth.clear();
      window.location.href = "/login";
    });
  }

  function runCleanups() {
    state.cleanups.forEach((fn) => {
      try {
        fn();
      } catch (e) {
        /* noop */
      }
    });
    state.cleanups = [];
  }

  async function route() {
    const key = currentKey();
    const hash = window.location.hash.replace(/^#\/?/, "");
    state.activeKey = key;

    const view = (window.VIEWS || {})[key] || (window.VIEWS || {}).notFound;
    if (!view) return;

    runCleanups();
    const root = document.getElementById("view");
    root.innerHTML = renderHeader(key);
    bindHeader();

    const container = document.createElement("main");
    container.className = "page";
    root.appendChild(container);

    try {
      await view.render(container, hash.split("/").slice(1), state);
    } catch (error) {
      container.innerHTML = `<div class="table-wrap"><div class="table-empty">加载失败：${escapeHtml(
        error.message
      )}</div></div>`;
    }
  }

  function onCleanup(fn) {
    state.cleanups.push(fn);
  }

  window.onCleanup = onCleanup;
  window.refreshView = route;

  async function boot() {
    if (!Auth.token) {
      window.location.href = "/login";
      return;
    }
    try {
      state.user = await api.me();
      Auth.save(Auth.token, state.user);
    } catch (error) {
      return; // request() 已跳转登录页
    }
    window.addEventListener("hashchange", route);
    if (!window.location.hash) window.location.hash = "#/apps";
    await route();
  }

  boot();
})();
