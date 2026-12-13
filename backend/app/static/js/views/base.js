/* 视图：大模型应用 / 大模型开发平台 / 404 */
(function () {
  const I = window.ICONS;

  window.VIEWS = window.VIEWS || {};

  const card = (icon, title, desc) => `
    <div class="card entry-card">
      <div class="card-head"><span class="icon">${icon}</span><h3>${title}</h3></div>
      <div class="card-body"><p class="entry-desc">${desc}</p></div>
    </div>`;

  window.VIEWS.apps = {
    async render(root) {
      root.innerHTML = `
        <h2 class="section-title">大模型应用</h2>
        <div class="grid-3">
          ${card(I.monitor, "文本对话", "选择模型进行多轮对话，支持温度、最大长度等参数调节")}
          ${card(I.cloud, "图片理解", "上传图片让模型描述画面内容、提取图表信息")}
          ${card(I.book, "语音交互", "请求式语音识别与合成，适合课堂演示")}
        </div>
        <p class="muted" style="margin-top:18px">
          模型接入在后续版本开放；本版本已完成课堂平台、竞赛报名系统与管理系统的完整流程。
        </p>`;
    },
  };

  window.VIEWS.dev = {
    async render(root) {
      const [overview, mine] = await Promise.all([api.overview(), api.userResources()]);
      const storage = overview.storage;

      root.innerHTML = `
        <h2 class="section-title">大模型开发平台</h2>
        <div class="grid-2 mb-18">
          <div class="card">
            <div class="card-head"><span class="icon">${I.monitor}</span><h3>算力使用</h3></div>
            <div class="card-body" style="padding-top:14px">
              <div class="metric-row" style="grid-template-columns:repeat(2,minmax(0,1fr))">
                <div class="metric"><div class="metric-label">CPU 使用率</div><div class="metric-value green">${overview.cpu}%</div></div>
                <div class="metric"><div class="metric-label">GPU 使用率</div><div class="metric-value blue">${overview.gpu}%</div></div>
              </div>
            </div>
          </div>
          <div class="card">
            <div class="card-head"><span class="icon">${I.cloud}</span><h3>存储用量</h3></div>
            <div class="card-body" style="padding-top:14px">
              <div class="metric-row" style="grid-template-columns:repeat(2,minmax(0,1fr))">
                <div class="metric"><div class="metric-label">已用</div><div class="metric-value orange">${storage.used_gb} GB</div></div>
                <div class="metric"><div class="metric-label">剩余</div><div class="metric-value green">${storage.free_gb} GB</div></div>
              </div>
            </div>
          </div>
        </div>
        <div class="grid-2">
          <div class="card">
            <div class="card-head"><span class="icon">${I.user}</span><h3>我的配额</h3></div>
            <div class="card-body">
              ${
                mine.items.length
                  ? `<ul style="margin:0;padding-left:18px;line-height:2;color:#4b5563">${mine.items
                      .map(
                        (a) =>
                          `<li>${escapeHtml(a.resource_name)}：${escapeHtml(a.amount_text)}</li>`
                      )
                      .join("")}</ul>`
                  : '<p class="entry-desc">尚未分配算力额度，请联系管理员在「资源分配」中开通。</p>'
              }
            </div>
          </div>
          <div class="card">
            <div class="card-head"><span class="icon">${I.book}</span><h3>常用入口</h3></div>
            <div class="card-body">
              <p class="entry-desc" style="line-height:2">
                Jupyter 开发环境：<span class="muted">http://127.0.0.1:8888（示例地址）</span><br />
                数据集目录：<span class="muted">/data/datasets</span><br />
                微调产物：<span class="muted">/data/models</span>
              </p>
            </div>
          </div>
        </div>`;
    },
  };

  window.VIEWS.notFound = {
    async render(root) {
      root.innerHTML = '<div class="empty-state">页面不存在</div>';
    },
  };
})();
