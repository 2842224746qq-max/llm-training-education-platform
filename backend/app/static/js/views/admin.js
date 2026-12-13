/* 视图：管理系统（入口页 / 系统健康监控 / 用户管理 / 资源分配） */
(function () {
  const I = window.ICONS;
  const ROLE_LABEL = { admin: "管理员", teacher: "教师", student: "学生" };
  const ROLE_COLOR = { admin: "#722ed1", teacher: "#1677ff", student: "#52c41a" };

  /* ============================================ 入口页 */
  function adminHome(root) {
    const entries = [
      {
        key: "health",
        title: "系统健康监控",
        icon: I.monitor,
        desc: "实时查看GPU使用率、存储空间、在线教师、学生数等关键指标",
      },
      { key: "users", title: "用户管理", icon: I.user, desc: "查看、增加、删除教师和学生账号" },
      { key: "resources", title: "资源分配", icon: I.cloud, desc: "为教师和学生分配资源和算力" },
    ];

    root.innerHTML = `<div class="grid-3">${entries
      .map(
        (e) => `
      <div class="card entry-card" data-entry="${e.key}">
        <div class="card-head"><span class="icon">${e.icon}</span><h3>${e.title}</h3></div>
        <div class="card-body"><p class="entry-desc">${e.desc}</p></div>
      </div>`
      )
      .join("")}</div>`;

    root.querySelectorAll("[data-entry]").forEach((el) => {
      el.onclick = () => {
        window.location.hash = `#/admin/${el.dataset.entry}`;
      };
    });
  }

  /* ============================================ 系统健康监控 */
  window.viewHealth = {
    async render(root) {
      root.innerHTML = `
        <div class="grid-2 mb-18">
          <div class="card chart-card">
            <div class="card-head"><h3>CPU监控</h3></div>
            <div class="chart-body" id="cpu-chart"></div>
          </div>
          <div class="card chart-card">
            <div class="card-head"><h3>GPU监控</h3></div>
            <div class="chart-body" id="gpu-chart"></div>
          </div>
        </div>
        <div class="grid-2">
          <div class="card">
            <div class="card-head"><h3>仪表盘数据</h3></div>
            <div class="card-body" style="padding:8px 20px 0">
              <div class="metric-row" id="metric-top"></div>
              <div class="metric-row" id="metric-bottom" style="grid-template-columns:repeat(2,minmax(0,1fr));border-top:1px solid #f0f2f5"></div>
            </div>
          </div>
          <div class="card">
            <div class="card-head"><h3>存储监控</h3></div>
            <div class="storage-body" id="storage-panel"></div>
          </div>
        </div>`;

      const cpuEl = root.querySelector("#cpu-chart");
      const gpuEl = root.querySelector("#gpu-chart");
      const topEl = root.querySelector("#metric-top");
      const bottomEl = root.querySelector("#metric-bottom");
      const storageEl = root.querySelector("#storage-panel");

      async function tick() {
        const [overview, history] = await Promise.all([api.overview(), api.history(30)]);
        cpuEl.innerHTML = window.lineChart({
          title: "CPU监控",
          labels: history.timestamps,
          series: [{ name: "CPU使用率", color: "#52c41a", data: history.cpu }],
        });
        gpuEl.innerHTML = window.lineChart({
          title: "GPU监控",
          labels: history.timestamps,
          series: [{ name: "GPU使用率", color: "#1677ff", data: history.gpu }],
        });

        topEl.innerHTML = `
          <div class="metric"><div class="metric-label">总教师数</div><div class="metric-value blue">${overview.teachers}</div></div>
          <div class="metric"><div class="metric-label">总学生数</div><div class="metric-value green">${overview.students}</div></div>
          <div class="metric"><div class="metric-label">在线教师数</div><div class="metric-value purple">${overview.online_teachers}</div></div>
          <div class="metric"><div class="metric-label">在线学生数</div><div class="metric-value pink">${overview.online_students}</div></div>`;

        bottomEl.innerHTML = `
          <div class="metric"><div class="metric-label">CPU使用率</div><div class="metric-value green">${overview.cpu}%</div></div>
          <div class="metric"><div class="metric-label">GPU使用率</div><div class="metric-value blue">${overview.gpu}%</div></div>`;

        const s = overview.storage;
        storageEl.innerHTML = `
          <div class="storage-percent">${s.percent}%</div>
          <div class="storage-label">存储使用率</div>
          <div class="storage-figures">
            <div class="used">已用 ${s.used_gb} GB</div>
            <div class="total">总量 ${s.total_gb} GB</div>
            <div class="free">剩余 ${s.free_gb} GB</div>
          </div>
          <div class="progress-track"><div class="progress-bar" style="width:${Math.min(
            s.percent,
            100
          )}%"></div></div>`;
      }

      await tick();
      const timer = setInterval(() => {
        tick().catch(() => {});
      }, 3000);
      window.onCleanup(() => clearInterval(timer));
    },
  };

  /* ============================================ 用户管理 */
  window.viewUsers = {
    async render(root) {
      const state = { role: "全部", q: "", page: 1, size: 10, total: 0, items: [] };

      root.innerHTML = `
        <div class="toolbar">
          <div class="toolbar-left">
            <div class="chip-group" id="role-chips">
              ${["全部", "教师", "学生", "管理员"]
                .map(
                  (r) =>
                    `<button class="chip ${r === state.role ? "active" : ""}" data-role="${r}">${r}</button>`
                )
                .join("")}
            </div>
            <span class="search-inline"><input id="user-search" placeholder="搜索用户名 / 姓名" /></span>
          </div>
          <button class="btn btn-primary" id="add-user">新增用户</button>
        </div>
        <div id="user-table"></div>
        <div class="toolbar" style="margin-top:16px">
          <span class="muted" id="user-total"></span>
          <span class="row-gap">
            <button class="btn btn-sm" id="prev-page">上一页</button>
            <button class="btn btn-sm" id="next-page">下一页</button>
          </span>
        </div>`;

      const tableEl = root.querySelector("#user-table");
      const totalEl = root.querySelector("#user-total");

      async function load() {
        const params = { page: state.page, size: state.size };
        if (state.role !== "全部") params.role = { 教师: "teacher", 学生: "student", 管理员: "admin" }[state.role];
        if (state.q.trim()) params.q = state.q.trim();

        const data = await api.listUsers(params);
        state.items = data.items;
        state.total = data.total;

        tableEl.innerHTML = `
          <div class="table-wrap">
            <table class="data-table">
              <thead><tr>
                <th>用户名</th><th>姓名</th><th>角色</th><th>学校</th><th>状态</th><th>创建时间</th><th>操作</th>
              </tr></thead>
              <tbody>
                ${
                  data.items.length
                    ? data.items
                        .map(
                          (u) => `
                  <tr data-user="${u.id}">
                    <td style="color:#111827">${escapeHtml(u.username)}</td>
                    <td>${escapeHtml(u.name)}</td>
                    <td><span class="badge" style="color:${ROLE_COLOR[u.role]}">${ROLE_LABEL[u.role] || u.role}</span></td>
                    <td>${escapeHtml(u.school || "-")}</td>
                    <td><span class="status-tag status-${u.status === "active" ? "active" : "disabled"}">${
                            u.status === "active" ? "正常" : "已停用"
                          }</span></td>
                    <td>${formatDate(u.created_at)}</td>
                    <td>
                      <button class="btn-link" data-view="${u.id}">查看</button>
                      <button class="btn-link" data-edit="${u.id}">编辑</button>
                      <button class="btn-link danger" data-del="${u.id}">删除</button>
                    </td>
                  </tr>`
                        )
                        .join("")
                    : `<tr><td colspan="7"><div class="table-empty">没有匹配的账号</div></td></tr>`
                }
              </tbody>
            </table>
          </div>`;

        totalEl.textContent = `共 ${data.total} 个账号，第 ${state.page} / ${Math.max(
          1,
          Math.ceil(data.total / state.size)
        )} 页`;

        bind();
      }

      function bind() {
        tableEl.querySelectorAll("[data-view]").forEach((btn) => {
          btn.onclick = () => {
            const user = state.items.find((u) => String(u.id) === btn.dataset.view);
            if (!user) return;
            openModal(
              "账号信息",
              `<div class="form-grid">
                ${[
                  ["用户名", user.username],
                  ["姓名", user.name],
                  ["角色", ROLE_LABEL[user.role] || user.role],
                  ["学校", user.school || "-"],
                  ["邮箱", user.email || "-"],
                  ["状态", user.status === "active" ? "正常" : "已停用"],
                  ["创建时间", formatDate(user.created_at)],
                ]
                  .map(
                    ([k, v]) =>
                      `<div class="row-between" style="border-bottom:1px dashed #f0f2f5;padding-bottom:8px">
                        <span class="muted">${k}</span><span>${escapeHtml(v)}</span>
                      </div>`
                  )
                  .join("")}
              </div>`,
              { okText: "关闭", onOk: () => true, hideCancel: true }
            );
          };
        });

        tableEl.querySelectorAll("[data-edit]").forEach((btn) => {
          btn.onclick = () => {
            const user = state.items.find((u) => String(u.id) === btn.dataset.edit);
            if (user) editUser(user, load);
          };
        });

        tableEl.querySelectorAll("[data-del]").forEach((btn) => {
          btn.onclick = () => {
            const user = state.items.find((u) => String(u.id) === btn.dataset.del);
            if (!user) return;
            openModal(
              "删除账号",
              `<p class="entry-desc">确定删除账号 <b>${escapeHtml(user.name)}（${escapeHtml(
                user.username
              )}）</b> 吗？该操作会同时清理其资源配额与队伍关系，且不可恢复。</p>`,
              {
                okText: "确认删除",
                onOk: async () => {
                  await api.deleteUser(user.id);
                  toast("已删除账号");
                  if (state.items.length === 1 && state.page > 1) state.page -= 1;
                  await load();
                },
              }
            );
          };
        });
      }

      function userForm(user = {}) {
        const currentRole = user.role || "student";
        return `<div class="form-grid">
          <div class="form-row">
            <label>用户名</label>
            <input id="f-username" value="${escapeHtml(user.username || "")}" ${
              user.id ? "disabled" : ""
            } placeholder="登录账号，例如 student05" />
          </div>
          <div class="form-row">
            <label>姓名</label>
            <input id="f-name" value="${escapeHtml(user.name || "")}" placeholder="真实姓名" />
          </div>
          <div class="form-row">
            <label>角色</label>
            <select id="f-role">
              ${["teacher", "student", "admin"]
                .map(
                  (v) => `<option value="${v}" ${currentRole === v ? "selected" : ""}>${ROLE_LABEL[v]}</option>`
                )
                .join("")}
            </select>
          </div>
          <div class="form-row">
            <label>学校</label>
            <input id="f-school" value="${escapeHtml(user.school || "")}" placeholder="所属学校" />
          </div>
          ${
            user.id
              ? `<div class="form-row">
                  <label>状态</label>
                  <select id="f-status">
                    <option value="active" ${user.status === "active" ? "selected" : ""}>正常</option>
                    <option value="disabled" ${user.status === "disabled" ? "selected" : ""}>停用</option>
                  </select>
                </div>`
              : ""
          }
          <div class="form-row">
            <label>${user.id ? "重置密码（留空则不修改）" : "初始密码"}</label>
            <input id="f-password" type="password" placeholder="${
              user.id ? "留空保持原密码" : "默认 123456"
            }" />
          </div>
        </div>`;
      }

      function addUser() {
        openModal("新增用户", userForm(), {
          okText: "创建",
          onOk: async (mask) => {
            const username = mask.querySelector("#f-username").value.trim();
            const name = mask.querySelector("#f-name").value.trim();
            if (username.length < 2) {
              toast("用户名至少 2 个字符");
              return false;
            }
            if (!name) {
              toast("请填写姓名");
              return false;
            }
            const password = mask.querySelector("#f-password").value || "123456";
            if (password.length < 6) {
              toast("密码至少 6 位");
              return false;
            }
            await api.createUser({
              username,
              name,
              role: mask.querySelector("#f-role").value,
              school: mask.querySelector("#f-school").value.trim(),
              password,
            });
            toast("账号创建成功");
            await load();
          },
        });
      }

      function editUser(user, reload) {
        openModal("编辑用户", userForm(user), {
          okText: "保存",
          onOk: async (mask) => {
            const body = {
              name: mask.querySelector("#f-name").value.trim(),
              role: mask.querySelector("#f-role").value,
              school: mask.querySelector("#f-school").value.trim(),
              status: mask.querySelector("#f-status")?.value,
            };
            const password = mask.querySelector("#f-password").value;
            if (password) body.password = password;
            await api.updateUser(user.id, body);
            toast("已保存");
            await reload();
          },
        });
      }

      root.querySelector("#role-chips").addEventListener("click", (event) => {
        const chip = event.target.closest(".chip");
        if (!chip) return;
        state.role = chip.dataset.role;
        state.page = 1;
        root
          .querySelectorAll("#role-chips .chip")
          .forEach((c) => c.classList.toggle("active", c === chip));
        load().catch((e) => toast(e.message));
      });

      let timer = null;
      root.querySelector("#user-search").addEventListener("input", (event) => {
        clearTimeout(timer);
        timer = setTimeout(() => {
          state.q = event.target.value;
          state.page = 1;
          load().catch((e) => toast(e.message));
        }, 250);
      });

      root.querySelector("#add-user").onclick = addUser;
      root.querySelector("#prev-page").onclick = () => {
        if (state.page > 1) {
          state.page -= 1;
          load().catch((e) => toast(e.message));
        }
      };
      root.querySelector("#next-page").onclick = () => {
        if (state.page * state.size < state.total) {
          state.page += 1;
          load().catch((e) => toast(e.message));
        }
      };

      window.onCleanup(() => clearTimeout(timer));
      await load();
    },
  };

  /* ============================================ 资源分配 */
  window.viewResources = {
    async render(root) {
      const state = { tab: "all" };

      root.innerHTML = `
        <div class="toolbar">
          <div class="tabs" style="flex:1;border-bottom:none">
            <button class="tab active" data-tab="all">系统所有资源</button>
            <button class="tab" data-tab="available">可用资源</button>
            <button class="tab" data-tab="user">用户资源</button>
          </div>
          <button class="btn btn-primary" id="assign-btn">分配资源</button>
        </div>
        <div id="resource-body"></div>`;

      const bodyEl = root.querySelector("#resource-body");

      async function load() {
        bodyEl.innerHTML = '<div class="table-wrap"><div class="table-empty">加载中…</div></div>';

        if (state.tab === "all" || state.tab === "available") {
          const data =
            state.tab === "all" ? await api.resources() : await api.availableResources();
          const isAvailable = state.tab === "available";
          bodyEl.innerHTML = `
            <div class="table-wrap">
              <table class="data-table">
                <thead><tr>
                  <th>ID</th><th>资源名称</th><th>资源类型</th>
                  <th>${isAvailable ? "可分配数量" : "总数量"}</th>
                  ${isAvailable ? "<th>总数量</th>" : "<th>已分配</th>"}
                  <th>创建时间</th>
                </tr></thead>
                <tbody>
                  ${
                    data.items.length
                      ? data.items
                          .map(
                            (r) => `
                    <tr>
                      <td>${r.id}</td>
                      <td style="color:#111827">${escapeHtml(r.name)}</td>
                      <td>${escapeHtml(r.type)}</td>
                      <td>${isAvailable ? `${r.available} ${escapeHtml(r.unit)}` : escapeHtml(r.total_text)}</td>
                      <td>${isAvailable ? escapeHtml(r.total_text) : `${r.allocated} ${escapeHtml(r.unit)}`}</td>
                      <td>${formatDate(r.created_at, false)} 00:00:00</td>
                    </tr>`
                          )
                          .join("")
                      : `<tr><td colspan="6"><div class="table-empty">暂无可用资源</div></td></tr>`
                  }
                </tbody>
              </table>
            </div>`;
          return;
        }

        const data = await api.allocations();
        bodyEl.innerHTML = `
          <div class="table-wrap">
            <table class="data-table">
              <thead><tr>
                <th>ID</th><th>用户</th><th>资源名称</th><th>数量</th><th>分配时间</th>
              </tr></thead>
              <tbody>
                ${
                  data.items.length
                    ? data.items
                        .map(
                          (a) => `
                  <tr>
                    <td>${a.id}</td>
                    <td><span class="avatar-sm">${escapeHtml((a.user_name || "U").slice(0, 1))}</span>${escapeHtml(
                            a.user_name
                          )}</td>
                    <td>${escapeHtml(a.resource_name)}</td>
                    <td>${escapeHtml(a.amount_text)}</td>
                    <td>${formatDate(a.created_at)}</td>
                  </tr>`
                        )
                        .join("")
                    : `<tr><td colspan="5"><div class="table-empty">还没有给任何账号分配资源</div></td></tr>`
                }
              </tbody>
            </table>
          </div>`;
      }

      root.querySelectorAll(".tab").forEach((tab) => {
        tab.onclick = () => {
          state.tab = tab.dataset.tab;
          root.querySelectorAll(".tab").forEach((t) => t.classList.toggle("active", t === tab));
          load().catch((e) => toast(e.message));
        };
      });

      root.querySelector("#assign-btn").onclick = async () => {
        const [resources, users] = await Promise.all([
          api.availableResources(),
          api.userOptions({ role: "" }),
        ]);
        if (!resources.items.length) {
          toast("没有可分配的资源");
          return;
        }
        openModal(
          "分配资源",
          `<div class="form-grid">
            <div class="form-row">
              <label>资源</label>
              <select id="a-resource">
                ${resources.items
                  .map(
                    (r) =>
                      `<option value="${r.id}">${escapeHtml(r.name)}（剩余 ${r.available} ${escapeHtml(
                        r.unit
                      )}）</option>`
                  )
                  .join("")}
              </select>
            </div>
            <div class="form-row">
              <label>分配给</label>
              <select id="a-user">
                ${users.items
                  .filter((u) => u.username !== "admin")
                  .map(
                    (u) =>
                      `<option value="${u.id}">${escapeHtml(u.name)}（${escapeHtml(u.username)}）</option>`
                  )
                  .join("")}
              </select>
            </div>
            <div class="form-row">
              <label>分配数量</label>
              <input id="a-amount" type="number" min="0.1" step="0.1" value="1" />
              <div class="hint">数量不能超过该资源的可分配余量</div>
            </div>
          </div>`,
          {
            okText: "确认分配",
            onOk: async (mask) => {
              const amount = Number(mask.querySelector("#a-amount").value);
              if (!amount || amount <= 0) {
                toast("请输入有效数量");
                return false;
              }
              await api.assignResource({
                resource_id: Number(mask.querySelector("#a-resource").value),
                user_id: Number(mask.querySelector("#a-user").value),
                amount,
              });
              toast("分配成功");
              await load();
            },
          }
        );
      };

      await load();
    },
  };

  /* ============================================ 路由分发 */
  window.VIEWS.admin = {
    async render(root, segments, appState) {
      if (appState.user?.role !== "admin") {
        root.innerHTML =
          '<div class="empty-state">管理系统仅对平台管理员开放，请使用管理员账号登录</div>';
        return;
      }
      const section = segments[0] || "";
      if (!section) return adminHome(root);
      const view = { health: window.viewHealth, users: window.viewUsers, resources: window.viewResources }[
        section
      ];
      if (!view) {
        root.innerHTML = '<div class="empty-state">页面不存在</div>';
        return;
      }
      root.innerHTML = `
        <div class="mb-12">
          <button class="btn-link" data-back style="padding-left:0">← 返回管理系统</button>
        </div>
        <div id="admin-sub"></div>`;
      root.querySelector("[data-back]").onclick = () => {
        window.location.hash = "#/admin";
      };
      await view.render(root.querySelector("#admin-sub"));
    },
  };
})();
