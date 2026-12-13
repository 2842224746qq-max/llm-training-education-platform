/* 简易前端视图：先接通后端接口，界面在后续分支中完善 */
(function () {
  const I = window.ICONS;

  const simpleTable = (columns, rows, empty = "暂无数据") => `
    <div class="table-wrap">
      <table class="data-table">
        <thead><tr>${columns.map((c) => `<th>${c.label}</th>`).join("")}</tr></thead>
        <tbody>
          ${
            rows.length
              ? rows
                  .map((row) => `<tr>${columns.map((c) => `<td>${c.render(row)}</td>`).join("")}</tr>`)
                  .join("")
              : `<tr><td colspan="${columns.length}"><div class="table-empty">${empty}</div></td></tr>`
          }
        </tbody>
      </table>
    </div>`;

  /* ------------------------------------------------ 大模型应用 */
  window.VIEWS = window.VIEWS || {};
  window.VIEWS.apps = {
    async render(root) {
      root.innerHTML = `
        <h2 class="section-title">大模型应用</h2>
        <div class="grid-3">
          ${[
            ["文本对话", "选择模型进行多轮对话，支持温度、最大长度等参数调节"],
            ["图片理解", "上传图片让模型描述画面内容、提取图表信息"],
            ["语音交互", "请求式语音识别与合成，适合课堂演示"],
          ]
            .map(
              ([title, desc]) => `
            <div class="card entry-card">
              <div class="card-head">${I.monitor}<h3>${title}</h3></div>
              <div class="card-body"><p class="entry-desc">${desc}</p></div>
            </div>`
            )
            .join("")}
        </div>
        <p class="muted" style="margin-top:18px">该模块的模型接入在后续版本开放，本期提供课程、竞赛与管理系统完整流程。</p>`;
    },
  };

  /* ------------------------------------------------ 开发平台 */
  window.VIEWS.dev = {
    async render(root) {
      const [overview, mine] = await Promise.all([api.overview(), api.userResources()]);
      root.innerHTML = `
        <h2 class="section-title">大模型开发平台</h2>
        <div class="grid-2">
          <div class="card">
            <div class="card-head">${I.monitor}<h3>算力使用</h3></div>
            <div class="card-body">
              <div class="metric-row" style="grid-template-columns:repeat(2,1fr)">
                <div class="metric"><div class="metric-label">CPU 使用率</div><div class="metric-value green">${overview.cpu}%</div></div>
                <div class="metric"><div class="metric-label">GPU 使用率</div><div class="metric-value blue">${overview.gpu}%</div></div>
              </div>
            </div>
          </div>
          <div class="card">
            <div class="card-head">${I.cloud}<h3>我的配额</h3></div>
            <div class="card-body">
              ${
                mine.items.length
                  ? `<ul style="margin:0;padding-left:18px;line-height:2;color:#4b5563">${mine.items
                      .map((a) => `<li>${escapeHtml(a.resource_name)}：${escapeHtml(a.amount_text)}</li>`)
                      .join("")}</ul>`
                  : '<p class="entry-desc">尚未分配算力额度，请联系管理员在「资源分配」中开通。</p>'
              }
            </div>
          </div>
        </div>`;
    },
  };

  /* ------------------------------------------------ 课堂平台（简版） */
  window.VIEWS.classroom = {
    async render(root) {
      const { items } = await api.courses();
      root.innerHTML = `
        <h2 class="section-title">课堂平台</h2>
        ${simpleTable(
          [
            { label: "课程名称", render: (c) => escapeHtml(c.title) },
            { label: "学历", render: (c) => escapeHtml(c.level) },
            { label: "方向", render: (c) => escapeHtml(c.category) },
            { label: "章节数", render: (c) => c.chapters },
            { label: "学时", render: (c) => `${c.hours} 小时` },
          ],
          items
        )}`;
    },
  };

  /* ------------------------------------------------ 竞赛报名（简版） */
  window.VIEWS.competition = {
    async render(root) {
      const { items } = await api.competitions();
      root.innerHTML = `
        <h2 class="section-title">竞赛报名系统</h2>
        ${simpleTable(
          [
            { label: "赛事名称", render: (c) => escapeHtml(c.title) },
            { label: "状态", render: (c) => escapeHtml(c.status) },
            { label: "队伍规模", render: (c) => `${c.team_size_min}-${c.team_size_max} 人` },
            { label: "报名截止", render: (c) => formatDate(c.signup_end, false) },
            { label: "队伍数", render: (c) => c.team_count },
          ],
          items
        )}`;
    },
  };

  /* ------------------------------------------------ 管理系统（简版） */
  window.VIEWS.admin = {
    async render(root, segments) {
      const section = segments[0] || "";

      const entries = [
        { key: "health", title: "系统健康监控", icon: I.monitor, desc: "实时查看GPU使用率、存储空间、在线教师、学生数等关键指标" },
        { key: "users", title: "用户管理", icon: I.user, desc: "查看、增加、删除教师和学生账号" },
        { key: "resources", title: "资源分配", icon: I.cloud, desc: "为教师和学生分配资源和算力" },
      ];

      if (!section) {
        root.innerHTML = `<div class="grid-3">${entries
          .map(
            (e) => `
          <div class="card entry-card" data-entry="${e.key}">
            <div class="card-head" style="color:var(--blue)">${e.icon}<h3 style="color:var(--text)">${e.title}</h3></div>
            <div class="card-body"><p class="entry-desc">${e.desc}</p></div>
          </div>`
          )
          .join("")}</div>`;
        root.querySelectorAll("[data-entry]").forEach((el) => {
          el.onclick = () => {
            window.location.hash = `#/admin/${el.dataset.entry}`;
          };
        });
        return;
      }

      if (section === "health") {
        const [overview, history] = await Promise.all([api.overview(), api.history(30)]);
        const s = overview.storage;
        root.innerHTML = `
          <h2 class="section-title">系统健康监控</h2>
          <div class="grid-2 mb-18">
            <div class="card"><div class="card-head"><h3>CPU 监控</h3></div><div class="card-body">
              <p class="entry-desc">当前 ${overview.cpu}%，最近采样 ${history.timestamps.length} 个点</p></div></div>
            <div class="card"><div class="card-head"><h3>GPU 监控</h3></div><div class="card-body">
              <p class="entry-desc">当前 ${overview.gpu}%</p></div></div>
          </div>
          <div class="grid-2">
            <div class="card"><div class="card-head"><h3>仪表盘数据</h3></div><div class="card-body">
              <div class="metric-row">
                <div class="metric"><div class="metric-label">总教师数</div><div class="metric-value blue">${overview.teachers}</div></div>
                <div class="metric"><div class="metric-label">总学生数</div><div class="metric-value green">${overview.students}</div></div>
                <div class="metric"><div class="metric-label">在线教师数</div><div class="metric-value purple">${overview.online_teachers}</div></div>
                <div class="metric"><div class="metric-label">在线学生数</div><div class="metric-value pink">${overview.online_students}</div></div>
              </div>
            </div></div>
            <div class="card"><div class="card-head"><h3>存储监控</h3></div><div class="card-body">
              <p class="entry-desc">已用 ${s.used_gb} GB / 总量 ${s.total_gb} GB（${s.percent}%），剩余 ${s.free_gb} GB</p></div></div>
          </div>`;
        return;
      }

      if (section === "users") {
        const { items } = await api.listUsers({ size: 50 });
        root.innerHTML = `
          <h2 class="section-title">用户管理</h2>
          ${simpleTable(
            [
              { label: "用户名", render: (u) => escapeHtml(u.username) },
              { label: "姓名", render: (u) => escapeHtml(u.name) },
              { label: "角色", render: (u) => ({ admin: "管理员", teacher: "教师", student: "学生" })[u.role] },
              { label: "学校", render: (u) => escapeHtml(u.school || "-") },
              { label: "状态", render: (u) => (u.status === "active" ? "正常" : "已停用") },
            ],
            items
          )}`;
        return;
      }

      if (section === "resources") {
        const { items } = await api.resources();
        root.innerHTML = `
          <h2 class="section-title">资源分配</h2>
          ${simpleTable(
            [
              { label: "ID", render: (r) => r.id },
              { label: "资源名称", render: (r) => escapeHtml(r.name) },
              { label: "资源类型", render: (r) => escapeHtml(r.type) },
              { label: "总数量", render: (r) => escapeHtml(r.total_text) },
              { label: "可分配", render: (r) => `${r.available} ${r.unit}` },
            ],
            items
          )}`;
      }
    },
  };

  window.VIEWS.notFound = {
    async render(root) {
      root.innerHTML = '<div class="table-wrap"><div class="table-empty">页面不存在</div></div>';
    },
  };
})();
