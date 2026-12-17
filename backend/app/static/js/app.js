/* 应用外壳：登录校验、顶部导航、哈希路由 */
(function () {
  const NAV = [
    { key: "apps", label: "大模型应用", path: "#/apps" },
    { key: "dev", label: "大模型开发平台", path: "#/dev" },
    { key: "teach", label: "教学智能体", path: "#/teach" },
    { key: "code", label: "在线编程", path: "#/code" },
    { key: "classroom", label: "课堂平台", path: "#/classroom" },
    { key: "competition", label: "竞赛报名系统", path: "#/competition" },
    { key: "admin", label: "管理系统", path: "#/admin" },
  ];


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

    // 任何页面都显示账号与退出按钮（以前只有「管理系统」页才有，其它页面找不到登出）
    const right = `
      <div class="user-chip" id="user-chip" title="点击切换账号（会退出当前登录）" style="cursor:pointer">
        <span class="avatar">${escapeHtml((state.user?.name || state.user?.username || "U").slice(0, 1))}</span>
        <span class="user-name">${escapeHtml(state.user?.username || "")}</span>
      </div>
      <button class="btn" id="logout-btn" title="退出登录 / 切换账号"
        style="margin-left:12px;height:36px;padding:0 16px">切换账号</button>`;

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
    const doLogout = async () => {
      try {
        await api.logout();
      } catch (e) {
        /* 忽略退出失败 */
      }
      Auth.clear();
      window.location.href = "/login";
    };
    document.getElementById("logout-btn")?.addEventListener("click", doLogout);
    document.getElementById("user-chip")?.addEventListener("click", doLogout);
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
