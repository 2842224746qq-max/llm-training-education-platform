/* 视图：大模型开发平台 —— 接 LLaMA Factory（数据集 / 基座模型 / 训练任务 / 推理体验）
 *
 * 数据全部来自 /api/dev/*，后端同机调 llamafactory-cli：
 *   训练 → 生成 config.yaml 起进程，日志解析出 loss 曲线
 *   推理 → 起 OpenAI 兼容服务，页面直接对话
 */
(function () {
  const I = window.ICONS;
  window.VIEWS = window.VIEWS || {};

  const STATUS_TEXT = {
    starting: "启动中",
    running: "训练中",
    stopping: "停止中",
    succeeded: "已完成",
    failed: "失败",
    stopped: "已停止",
  };
  const RUNNING = new Set(["starting", "running", "stopping"]);
  const TABS = [
    { key: "jobs", label: "训练任务" },
    { key: "new", label: "新建微调" },
    { key: "infer", label: "推理体验" },
    { key: "assets", label: "数据与基座" },
  ];

  const state = {
    tab: "jobs",
    overview: null,
    jobs: [],
    datasets: [],
    models: [],
    serve: null,
    detail: null, // { id, name, log, metrics }
    jobsSignature: "",
    timer: null,
    chat: { messages: [], busy: false },
    form: null,
  };

  const esc = (s) => escapeHtml(s == null ? "" : String(s));
  const canTrain = () => ["admin", "teacher"].includes((window.AppState?.user || {}).role);
  const mbToGb = (mb) => `${(Number(mb || 0) / 1024).toFixed(1)} GB`;

  function defaultForm() {
    const first = state.models[0];
    const demo = state.datasets.filter((d) => d.demo);
    const zh = demo.find((d) => d.name.includes("_zh"));
    const dataset = (zh || demo[0] || state.datasets[0] || {}).name || "";
    return {
      name: "LoRA 微调实验",
      base_model: first ? first.path : "",
      template: first ? first.template : "qwen",
      dataset,
      finetuning_type: "lora",
      lora_rank: 8,
      cutoff_len: 1024,
      batch_size: 1,
      grad_accum: 8,
      learning_rate: 0.0001,
      num_epochs: 3,
      max_samples: 0,
    };
  }

  /* ------------------------------------------------------------ 小组件 */

  function statusTag(status) {
    return `<span class="status-tag status-${esc(status)}">${esc(STATUS_TEXT[status] || status)}</span>`;
  }

  function progressBar(value, status) {
    const width = Math.max(0, Math.min(100, Number(value) || 0));
    const tone = status === "failed" ? "bar-red" : status === "succeeded" ? "bar-green" : "";
    return `<div class="progress-track progress-sm"><div class="progress-bar ${tone}" style="width:${width}%"></div></div>`;
  }

  /* loss 曲线：数据范围自适应，y 轴不写死百分比 */
  function lossSvg(series) {
    if (!series || !series.length) {
      return '<div class="table-empty">还没有 loss 数据，训练刚开始时要等几个 step</div>';
    }
    const W = 760;
    const H = 220;
    const PAD = { left: 56, right: 20, top: 22, bottom: 30 };
    const plotW = W - PAD.left - PAD.right;
    const plotH = H - PAD.top - PAD.bottom;
    const values = series.map((p) => p.loss);
    const max = Math.max(...values);
    const min = Math.min(...values);
    const span = max - min || 1;
    const xOf = (i) => PAD.left + (plotW * i) / Math.max(1, series.length - 1);
    const yOf = (v) => PAD.top + plotH * (1 - (v - min) / span);
    const points = series.map((p, i) => `${xOf(i).toFixed(1)},${yOf(p.loss).toFixed(1)}`).join(" ");
    const ticks = [max, (max + min) / 2, min]
      .map((v) => {
        const y = yOf(v);
        return `<line x1="${PAD.left}" y1="${y}" x2="${W - PAD.right}" y2="${y}" stroke="#eef0f3" />
          <text class="chart-axis-text" x="${PAD.left - 10}" y="${y + 4}" text-anchor="end">${v.toFixed(3)}</text>`;
      })
      .join("");
    return `<svg class="chart-svg loss-svg" viewBox="0 0 ${W} ${H}" preserveAspectRatio="xMidYMid meet">
        ${ticks}
        <polyline points="${points}" fill="none" stroke="#1677ff" stroke-width="1.8" stroke-linejoin="round" />
        <text class="chart-axis-text" x="${PAD.left}" y="${H - 8}">step 1</text>
        <text class="chart-axis-text" x="${W - PAD.right}" y="${H - 8}" text-anchor="end">step ${series.length}</text>
      </svg>`;
  }

  function gpuCard(gpu) {
    if (!gpu || !gpu.available) {
      return `<div class="metric"><div class="metric-label">GPU</div><div class="metric-value">未检测到</div></div>`;
    }
    return `
      <div class="metric">
        <div class="metric-label">显存占用</div>
        <div class="metric-value blue" id="mGpu">${mbToGb(gpu.used_mb)} / ${mbToGb(gpu.total_mb)}</div>
      </div>
      <div class="metric">
        <div class="metric-label">GPU 利用率</div>
        <div class="metric-value green" id="mUtil">${gpu.util}%</div>
      </div>`;
  }

  function metrics(overview) {
    const jobs = overview.jobs || {};
    const disk = overview.disk || {};
    return `
      <div class="card mb-18">
        <div class="card-head"><span class="icon">${I.monitor}</span><h3>算力与存储</h3>
          <span class="badge badge-soft">${esc(overview.sampled_at || "")}</span>
        </div>
        <div class="card-body" style="padding-top:16px">
          <div class="metric-row">
            ${gpuCard(overview.gpu)}
            <div class="metric">
              <div class="metric-label">训练任务</div>
              <div class="metric-value purple" id="mJobs">${jobs.running || 0} 个在跑 / ${jobs.total || 0} 个</div>
            </div>
            <div class="metric">
              <div class="metric-label">磁盘剩余</div>
              <div class="metric-value orange" id="mDisk">${disk.free_gb || 0} GB</div>
            </div>
            <div class="metric">
              <div class="metric-label">LLaMA Factory</div>
              <div class="metric-value ${overview.llamafactory.ready ? "green" : ""}" style="font-size:18px">
                ${overview.llamafactory.ready ? esc(overview.llamafactory.version || "已接入") : "未接入"}
              </div>
            </div>
          </div>
        </div>
      </div>`;
  }

  /* ------------------------------------------------------------ 训练任务页签 */

  function jobsTable() {
    if (!state.jobs.length) {
      return `<div class="table-wrap"><div class="table-empty">还没有训练任务，去「新建微调」跑第一个 LoRA。</div></div>`;
    }
    const rows = state.jobs
      .map((job) => {
        const running = RUNNING.has(job.status);
        return `
        <tr data-job="${job.id}">
          <td>
            <div style="font-weight:500">${esc(job.name)}</div>
            <div class="muted" style="font-size:12px">#${job.id} · ${esc(job.base_model)}</div>
          </td>
          <td>${esc(job.dataset)}</td>
          <td><span class="badge badge-soft">${
            job.finetuning_type === "qlora" ? `QLoRA ${job.quantization_bit}bit` : `LoRA r${job.lora_rank}`
          }</span></td>
          <td>${statusTag(job.status)}</td>
          <td style="min-width:130px">
            ${progressBar(job.progress, job.status)}
            <div class="muted" style="font-size:12px;margin-top:4px">
              ${job.progress || 0}% · epoch ${(job.epoch || 0).toFixed(2)}
              ${job.loss != null ? ` · loss ${job.loss}` : ""}
              ${job.status === "running" && !job.progress ? " · 准备数据中" : ""}
            </div>
          </td>
          <td class="muted" style="font-size:12px">${esc(formatDate(job.created_at))}</td>
          <td style="white-space:nowrap">
            <button class="btn-link" data-log="${job.id}">日志</button>
            ${running ? `<button class="btn-link danger" data-stop="${job.id}">停止</button>` : ""}
            ${job.has_adapter ? `<button class="btn-link" data-serve="${job.id}">推理</button>` : ""}
            ${!running ? `<button class="btn-link danger" data-del="${job.id}">删除</button>` : ""}
          </td>
        </tr>`;
      })
      .join("");

    return `
      <div class="table-wrap">
        <table class="data-table">
          <thead>
            <tr><th>任务</th><th>数据集</th><th>方式</th><th>状态</th><th>进度</th><th>创建时间</th><th>操作</th></tr>
          </thead>
          <tbody>${rows}</tbody>
        </table>
      </div>`;
  }

  function detailPanel() {
    if (!state.detail) return "";
    const job = state.detail;
    const metricsData = job.metrics || { series: [] };
    return `
      <div class="card mb-18" id="detailCard">
        <div class="card-head">
          <span class="icon">${I.monitor}</span>
          <h3>${esc(job.name)} · 训练曲线与日志</h3>
          <button class="btn btn-sm" data-close-detail>收起</button>
        </div>
        <div class="card-body" style="padding-top:10px">
          <div class="row-gap" style="gap:22px;margin-bottom:10px">
            <span class="muted">最新 loss：<b id="detLoss">${metricsData.loss ?? "-"}</b></span>
            <span class="muted">epoch：<b id="detEpoch">${(metricsData.epoch || 0).toFixed(2)}</b></span>
            <span class="muted">记录点：<b id="detPoints">${metricsData.points || 0}</b></span>
            <span class="muted">日志：${esc(job.log_path || "")}</span>
          </div>
          <div id="lossChart">${lossSvg(metricsData.series)}</div>
          <pre class="log-box" id="logBox">${esc(job.log || "")}</pre>
          <div class="row-between" style="margin-top:8px;align-items:center">
            <span class="muted" id="logHint" style="font-size:12px">日志每 3 秒刷新，默认跟到最新一行</span>
            <button class="btn btn-sm" id="logFollow">跳到最新</button>
          </div>
        </div>
      </div>`;
  }

  /* 轮询时只改这几个节点：日志框一直跟到最新一行，曲线也不闪 */
  function updateDetailInPlace() {
    const job = state.detail;
    if (!job) return;
    const metricsData = job.metrics || { series: [] };
    const set = (id, text) => {
      const el = document.getElementById(id);
      if (el) el.textContent = text;
    };
    set("detLoss", metricsData.loss ?? "-");
    set("detEpoch", (metricsData.epoch || 0).toFixed(2));
    set("detPoints", String(metricsData.points || 0));

    const chart = document.getElementById("lossChart");
    if (chart) chart.innerHTML = lossSvg(metricsData.series);

    const box = document.getElementById("logBox");
    if (box) {
      const atBottom = box.scrollHeight - box.scrollTop - box.clientHeight < 24;
      const follow = box.dataset.follow === "1" || atBottom;
      box.textContent = job.log || "";
      if (follow) box.scrollTop = box.scrollHeight;
    }
  }

  function renderJobs(body) {
    body.innerHTML = `
      <div class="toolbar">
        <div class="toolbar-left">
          <button class="btn btn-primary" data-goto="new">＋ 新建微调</button>
          <button class="btn" data-refresh>刷新</button>
        </div>
        <div class="muted" style="font-size:13px">每 3 秒自动刷新 · 训练与推理共用一块 GPU，同时只能跑一个</div>
      </div>
      ${detailPanel()}
      ${jobsTable()}`;
  }

  /* ------------------------------------------------------------ 新建微调页签 */

  function modelOptions(selected) {
    return state.models
      .map(
        (m) =>
          `<option value="${esc(m.path)}" data-template="${esc(m.template)}" ${m.path === selected ? "selected" : ""}>
            ${esc(m.org)}/${esc(m.name)}${m.is_adapter ? "（LoRA 适配器）" : ""}
          </option>`
      )
      .join("");
  }

  function datasetOptions(selected) {
    return state.datasets
      .map(
        (d) =>
          `<option value="${esc(d.name)}" ${d.name === selected ? "selected" : ""}>
            ${esc(d.name)}${d.rows ? `（${d.rows} 条）` : ""}${d.demo ? " · 示例" : ""}
          </option>`
      )
      .join("");
  }

  function renderNew(body) {
    const form = state.form;
    const disabled = canTrain() ? "" : "disabled";
    body.innerHTML = `
      <div class="card mb-18">
        <div class="card-head"><span class="icon">${I.book}</span><h3>新建 LoRA / QLoRA 微调</h3></div>
        <div class="card-body">
          ${
            canTrain()
              ? ""
              : '<p class="entry-desc" style="color:#d48806">学生账号可以看训练过程与日志，新建任务需要教师或管理员权限。</p>'
          }
          <div class="form-grid" style="grid-template-columns:repeat(3,minmax(0,1fr))">
            <div class="form-row">
              <label>任务名称</label>
              <input id="fName" value="${esc(form.name)}" ${disabled} />
            </div>
            <div class="form-row">
              <label>基座模型</label>
              <select id="fModel" ${disabled}>${modelOptions(form.base_model)}</select>
            </div>
            <div class="form-row">
              <label>数据集</label>
              <select id="fDataset" ${disabled}>${datasetOptions(form.dataset)}</select>
            </div>
            <div class="form-row">
              <label>对话模板 template</label>
              <input id="fTemplate" value="${esc(form.template)}" ${disabled} />
              <div class="hint">按基座模型自动带出，Qwen2.5 用 qwen、Qwen3 用 qwen3</div>
            </div>
            <div class="form-row">
              <label>微调方式</label>
              <select id="fType" ${disabled}>
                <option value="lora" ${form.finetuning_type === "lora" ? "selected" : ""}>LoRA（推荐，省显存）</option>
                <option value="qlora" ${form.finetuning_type === "qlora" ? "selected" : ""}>QLoRA 4bit（更省显存）</option>
              </select>
            </div>
            <div class="form-row">
              <label>LoRA rank</label>
              <input id="fRank" type="number" min="1" max="128" value="${form.lora_rank}" ${disabled} />
            </div>
            <div class="form-row">
              <label>截断长度 cutoff_len</label>
              <input id="fCutoff" type="number" min="128" max="8192" step="128" value="${form.cutoff_len}" ${disabled} />
            </div>
            <div class="form-row">
              <label>训练轮数 epochs</label>
              <input id="fEpochs" type="number" min="0.1" max="20" step="0.5" value="${form.num_epochs}" ${disabled} />
            </div>
            <div class="form-row">
              <label>学习率</label>
              <input id="fLr" type="number" step="0.00001" min="0.000001" value="${form.learning_rate}" ${disabled} />
            </div>
            <div class="form-row">
              <label>batch size</label>
              <input id="fBatch" type="number" min="1" max="32" value="${form.batch_size}" ${disabled} />
            </div>
            <div class="form-row">
              <label>梯度累积</label>
              <input id="fAccum" type="number" min="1" max="128" value="${form.grad_accum}" ${disabled} />
            </div>
            <div class="form-row">
              <label>最多样本数（0 表示全量）</label>
              <input id="fMaxSamples" type="number" min="0" value="${form.max_samples}" ${disabled} />
            </div>
          </div>
          <div class="row-between" style="margin-top:6px">
            <p class="entry-desc" style="margin:0">
              训练命令：<code>llamafactory-cli train runs/job-N/config.yaml</code> ·
              产物：<code>runs/job-N/out</code>（LoRA 适配器，可直接用于推理体验）
            </p>
            <button class="btn btn-primary" id="btnCreate" ${disabled}>开始训练</button>
          </div>
        </div>
      </div>`;
  }

  /* ------------------------------------------------------------ 推理体验页签 */

  function serveCard() {
    const serve = state.serve || {};
    if (serve.up) {
      return `
        <div class="card mb-18" id="serveCard">
          <div class="card-head"><span class="icon">${I.cloud}</span><h3>微调模型推理服务</h3>
            ${statusTag("running")}
          </div>
          <div class="card-body">
            <div class="metric-row">
              <div class="metric"><div class="metric-label">加载的模型</div>
                <div class="metric-value blue" style="font-size:18px">${esc(serve.model || "")}</div></div>
              <div class="metric"><div class="metric-label">服务端口</div>
                <div class="metric-value" style="font-size:18px">127.0.0.1:${serve.port}</div></div>
              <div class="metric"><div class="metric-label">启动时间</div>
                <div class="metric-value" style="font-size:18px">${esc(serve.started_at || "")}</div></div>
            </div>
            <button class="btn btn-danger btn-sm" data-stop-serve style="margin-top:12px">停止推理服务</button>
          </div>
        </div>`;
    }
    return `
      <div class="card mb-18" id="serveCard">
        <div class="card-head"><span class="icon">${I.cloud}</span><h3>微调模型推理服务</h3>
          ${statusTag("stopped")}
        </div>
        <div class="card-body">
          <p class="entry-desc" style="margin:0">
            还没有启动推理服务。训练成功后到「训练任务」里点「推理」即可加载 LoRA 适配器，
            启动后这里就能直接对话体验微调效果。
          </p>
        </div>
      </div>`;
  }

  function chatPanel() {
    const messages = state.chat.messages.length
      ? state.chat.messages
          .map(
            (m) => `
        <div class="msg ${m.role === "user" ? "msg-user" : "msg-bot"}">
          <div class="msg-avatar">${m.role === "user" ? "我" : "AI"}</div>
          <div class="msg-main"><div class="msg-body">${esc(m.content).replace(/\n/g, "<br />")}</div></div>
        </div>`
          )
          .join("")
      : '<p class="muted" style="text-align:center;padding:30px 0">先试着问一句：你叫什么名字？<br />（微调过的模型会用训练数据里的口吻回答）</p>';

    return `
      <div class="card">
        <div class="card-head"><span class="icon">${I.user}</span><h3>与微调后的模型对话</h3></div>
        <div class="card-body">
          <div class="chat-body" id="devChatBody" style="max-height:420px">${messages}</div>
          <div class="chat-input">
            <textarea id="devChatInput" rows="2" placeholder="输入问题，Enter 发送（Shift+Enter 换行）"
              ${state.serve && state.serve.up ? "" : "disabled"}></textarea>
            <button class="btn btn-primary" id="devChatSend" ${state.serve && state.serve.up ? "" : "disabled"}>
              ${state.chat.busy ? "推理中…" : "发送"}
            </button>
          </div>
          ${state.serve && state.serve.up ? "" : '<p class="entry-desc" style="margin-top:10px">推理服务未启动，输入框暂不可用。</p>'}
        </div>
      </div>`;
  }

  function renderInfer(body) {
    body.innerHTML = serveCard() + chatPanel();
  }

  /* ------------------------------------------------------------ 数据与基座页签 */

  function renderAssets(body) {
    const lfInfo = state.overview?.llamafactory || {};
    const local = state.overview?.local_llm || {};
    const datasets = state.datasets
      .map(
        (d) => `
      <tr>
        <td>${esc(d.name)}${d.demo ? ' <span class="badge badge-soft">示例</span>' : ""}</td>
        <td class="muted">${esc(d.file_name || "-")}</td>
        <td>${d.rows || "-"}</td>
        <td>${esc(d.format)}</td>
      </tr>`
      )
      .join("");

    const models = state.models
      .map(
        (m) => `
      <tr>
        <td>${esc(m.org)}/${esc(m.name)}</td>
        <td><span class="badge badge-soft">${esc(m.model_type || "-")}</span></td>
        <td class="muted">${esc(m.template)}</td>
        <td class="muted" style="font-size:12px">${esc(m.path)}</td>
      </tr>`
      )
      .join("");

    body.innerHTML = `
      <div class="card mb-18">
        <div class="card-head"><span class="icon">${I.monitor}</span><h3>LLaMA Factory 接入状态</h3>
          ${statusTag(lfInfo.ready ? "succeeded" : "failed")}
        </div>
        <div class="card-body" style="line-height:2.1">
          <div class="row-gap" style="gap:34px;flex-wrap:wrap">
            <span class="muted">安装目录：<b>${esc(lfInfo.home)}</b></span>
            <span class="muted">命令行：<b>${esc(lfInfo.cli)}</b></span>
            <span class="muted">版本：<b>${esc(lfInfo.version || "-")}</b></span>
            <span class="muted">运行目录：<b>${esc(lfInfo.runs_dir)}</b></span>
          </div>
          <div class="muted" style="margin-top:6px">模型目录：${esc((lfInfo.model_dirs || []).join("、") || "-")}</div>
          <div class="muted" style="margin-top:6px">
            本地对话模型：<b>${esc(local.model || "-")}</b>
            <span class="badge badge-soft">${local.up ? "运行中" : local.starting ? "加载中" : "未加载"}</span>
            <span style="margin-left:8px">端口 127.0.0.1:${esc(String(local.port || ""))} · 训练与推理会自动让它让出显存</span>
          </div>
        </div>
      </div>
      <div class="card mb-18">
        <div class="card-head"><span class="icon">${I.book}</span><h3>数据集（LLaMA Factory data/dataset_info.json）</h3>
          <div class="row-gap">
            <button class="btn btn-sm" id="btnUploadDataset" ${canTrain() ? "" : "disabled"}>上传自定义数据集</button>
          </div>
        </div>
        <div class="table-wrap" style="max-height:320px;overflow:auto">
          <table class="data-table">
            <thead><tr><th>名称</th><th>文件</th><th>条数</th><th>来源</th></tr></thead>
            <tbody>${datasets || '<tr><td colspan="4" class="table-empty">没有数据集</td></tr>'}</tbody>
          </table>
        </div>
      </div>
      <div class="card">
        <div class="card-head"><span class="icon">${I.cloud}</span><h3>可用基座模型（服务器模型盘）</h3>
          <span class="badge badge-soft">${state.models.length} 个</span>
        </div>
        <div class="table-wrap" style="max-height:420px;overflow:auto">
          <table class="data-table">
            <thead><tr><th>模型</th><th>类型</th><th>模板</th><th>路径</th></tr></thead>
            <tbody>${models || '<tr><td colspan="4" class="table-empty">没有扫描到模型目录</td></tr>'}</tbody>
          </table>
        </div>
      </div>`;
  }

  /* ------------------------------------------------------------ 外壳与事件 */

  function shell(root, full = true) {
    const overview = state.overview;
    const tabs = TABS.map(
      (t) => `<div class="tab ${t.key === state.tab ? "active" : ""}" data-tab="${t.key}">${t.label}</div>`
    ).join("");

    root.innerHTML = `
      <h2 class="section-title">大模型开发平台</h2>
      <p class="entry-desc" style="margin:-6px 0 16px">
        服务器上的 LLaMA Factory：选基座模型与数据集，配 LoRA 参数，一键开训；跑完可以直接加载适配器对话。
      </p>
      ${overview ? metrics(overview) : '<div class="card mb-18"><div class="card-body">加载中…</div></div>'}
      <div class="tabs">${tabs}</div>
      <div id="devBody"></div>`;
    bind(root);
    renderBody();
  }

  function renderBody() {
    const body = document.getElementById("devBody");
    if (!body) return;
    if (state.tab === "jobs") renderJobs(body);
    else if (state.tab === "new") renderNew(body);
    else if (state.tab === "infer") renderInfer(body);
    else renderAssets(body);
    bindBody(body);
  }

  function bind(root) {
    root.querySelectorAll("[data-tab]").forEach((el) => {
      el.onclick = () => {
        state.tab = el.dataset.tab;
        if (state.tab === "new" && !state.form) state.form = defaultForm();
        root.querySelectorAll("[data-tab]").forEach((t) => t.classList.toggle("active", t === el));
        renderBody();
      };
    });
  }

  function updateMetricsOnly() {
    const overview = state.overview;
    if (!overview) return;
    const gpuEl = document.getElementById("mGpu");
    const utilEl = document.getElementById("mUtil");
    if (gpuEl && overview.gpu?.available) {
      gpuEl.textContent = `${mbToGb(overview.gpu.used_mb)} / ${mbToGb(overview.gpu.total_mb)}`;
    }
    if (utilEl && overview.gpu?.available) utilEl.textContent = `${overview.gpu.util}%`;
    const jobs = overview.jobs || {};
    const jobsEl = document.getElementById("mJobs");
    if (jobsEl) jobsEl.textContent = `${jobs.running || 0} 个在跑 / ${jobs.total || 0} 个`;
    const diskEl = document.getElementById("mDisk");
    if (diskEl && overview.disk) diskEl.textContent = `${overview.disk.free_gb || 0} GB`;
  }

  function bindBody(body) {
    body.querySelectorAll("[data-goto]").forEach((el) => {
      el.onclick = () => {
        state.tab = el.dataset.goto;
        if (state.tab === "new" && !state.form) state.form = defaultForm();
        document.querySelectorAll(".tab").forEach((t) => t.classList.toggle("active", t.dataset.tab === state.tab));
        renderBody();
      };
    });
    body.querySelectorAll("[data-refresh]").forEach((el) => {
      el.onclick = async () => {
        await loadAll();
        renderBody();
      };
    });

    /* 任务行操作 */
    body.querySelectorAll("[data-log]").forEach((el) => {
      el.onclick = () => openDetail(Number(el.dataset.log));
    });
    body.querySelectorAll("[data-stop]").forEach((el) => {
      el.onclick = async () => {
        try {
          await api.stopTrainJob(Number(el.dataset.stop));
          toast("已发送停止指令");
          await loadJobs();
          renderBody();
        } catch (error) {
          toast(error.message);
        }
      };
    });
    body.querySelectorAll("[data-del]").forEach((el) => {
      el.onclick = async () => {
        if (!window.confirm("删除这条训练任务记录？（产物目录会保留在服务器上）")) return;
        try {
          await api.deleteTrainJob(Number(el.dataset.del));
          toast("已删除");
          await loadJobs();
          renderBody();
        } catch (error) {
          toast(error.message);
        }
      };
    });
    body.querySelectorAll("[data-serve]").forEach((el) => {
      el.onclick = async () => {
        el.disabled = true;
        el.textContent = "加载中…";
        try {
          await api.startServe(Number(el.dataset.serve));
          toast("推理服务已就绪");
          state.tab = "infer";
          state.chat.messages = [];
          await loadAll();
          shell(document.querySelector(".page"));
        } catch (error) {
          toast(error.message);
          el.disabled = false;
          el.textContent = "推理";
        }
      };
    });

    const logBox = body.querySelector("#logBox");
    if (logBox) {
      const hint = body.querySelector("#logHint");
      const nearBottom = () => logBox.scrollHeight - logBox.scrollTop - logBox.clientHeight < 24;
      logBox.dataset.follow = "1";
      logBox.scrollTop = logBox.scrollHeight; // 打开就先跳到最新
      logBox.onscroll = () => {
        const bottom = nearBottom();
        logBox.dataset.follow = bottom ? "1" : "";
        if (hint) hint.textContent = bottom ? "日志每 3 秒刷新，默认跟到最新一行" : "已暂停跟随（滚到底部自动恢复）";
      };
      const followBtn = body.querySelector("#logFollow");
      if (followBtn) {
        followBtn.onclick = () => {
          logBox.dataset.follow = "1";
          logBox.scrollTo({ top: logBox.scrollHeight, behavior: "smooth" });
        };
      }
    }

    const closeDetail = body.querySelector("[data-close-detail]");
    if (closeDetail) {
      closeDetail.onclick = () => {
        state.detail = null;
        renderBody();
      };
    }

    /* 新建任务 */
    const btnCreate = body.querySelector("#btnCreate");
    if (btnCreate) {
      const form = state.form;
      const bind = (id, key, parse = (v) => v) => {
        const input = body.querySelector(id);
        if (!input) return;
        const apply = () => {
          const raw = input.value.trim();
          if (parse === Number) {
            const num = Number(raw);
            // 输入到一半（清空 / 只打了个负号）不覆盖表单值，否则会变成 0 被后端判非法
            if (raw === "" || Number.isNaN(num)) return;
            form[key] = num;
          } else {
            form[key] = raw;
          }
        };
        const clamp = () => {
          const min = Number(input.min);
          const max = Number(input.max);
          const raw = input.value.trim();
          const num = Number(raw);
          if (raw === "" || Number.isNaN(num)) {
            input.value = String(form[key]); // 空着就还原成上一个有效值
            return;
          }
          let fixed = num;
          if (input.min !== "" && fixed < min) fixed = min;
          if (input.max !== "" && fixed > max) fixed = max;
          if (fixed !== num) input.value = String(fixed);
          form[key] = fixed;
        };
        input.oninput = apply;
        input.onchange = apply;
        input.onblur = clamp;
      };
      bind("#fName", "name");
      bind("#fTemplate", "template");
      bind("#fType", "finetuning_type");
      bind("#fRank", "lora_rank", Number);
      bind("#fCutoff", "cutoff_len", Number);
      bind("#fEpochs", "num_epochs", Number);
      bind("#fLr", "learning_rate", Number);
      bind("#fBatch", "batch_size", Number);
      bind("#fAccum", "grad_accum", Number);
      bind("#fMaxSamples", "max_samples", Number);
      bind("#fDataset", "dataset");

      const modelSelect = body.querySelector("#fModel");
      if (modelSelect) {
        modelSelect.onchange = () => {
          const option = modelSelect.selectedOptions[0];
          form.base_model = modelSelect.value;
          form.template = option?.dataset.template || form.template;
          const templateInput = body.querySelector("#fTemplate");
          if (templateInput) templateInput.value = form.template;
        };
      }

      const FIELDS = [
        ["#fName", "任务名称"],
        ["#fRank", "LoRA rank"],
        ["#fCutoff", "截断长度"],
        ["#fEpochs", "训练轮数"],
        ["#fLr", "学习率"],
        ["#fBatch", "batch size"],
        ["#fAccum", "梯度累积"],
        ["#fMaxSamples", "最多样本数"],
      ];

      btnCreate.onclick = async () => {
        const problems = [];
        FIELDS.forEach(([selector, label]) => {
          const el = body.querySelector(selector);
          if (!el) return;
          const raw = el.value.trim();
          const num = Number(raw);
          if (el.type !== "number") {
            if (!raw) problems.push(`${label}不能为空`);
            return;
          }
          if (raw === "" || Number.isNaN(num)) {
            problems.push(`${label}不能为空`);
            return;
          }
          if (el.min !== "" && num < Number(el.min)) problems.push(`${label}不能小于 ${el.min}`);
          if (el.max !== "" && num > Number(el.max)) problems.push(`${label}不能大于 ${el.max}`);
        });
        if (problems.length) {
          toast(problems[0]);
          return;
        }
        btnCreate.disabled = true;
        btnCreate.textContent = "提交中…";
        try {
          const job = await api.createTrainJob(form);
          toast(`任务 #${job.id} 已开跑`);
          state.tab = "jobs";
          state.detail = null;
          await loadAll();
          shell(document.querySelector(".page"));
        } catch (error) {
          toast(error.message);
          btnCreate.disabled = false;
          btnCreate.textContent = "开始训练";
        }
      };
    }

    /* 推理体验 */
    const stopServe = body.querySelector("[data-stop-serve]");
    if (stopServe) {
      stopServe.onclick = async () => {
        try {
          await api.stopServe();
          toast("推理服务已停止");
          await loadAll();
          renderBody();
        } catch (error) {
          toast(error.message);
        }
      };
    }

    const send = body.querySelector("#devChatSend");
    if (send) {
      const input = body.querySelector("#devChatInput");
      const submit = async () => {
        const text = (input?.value || "").trim();
        if (!text || state.chat.busy) return;
        state.chat.messages.push({ role: "user", content: text });
        state.chat.busy = true;
        renderBody();
        try {
          const result = await api.devChat({
            messages: state.chat.messages.map((m) => ({ role: m.role, content: m.content })),
            temperature: 0.7,
            max_tokens: 400,
          });
          state.chat.messages.push({
            role: "assistant",
            content: `${result.reply}\n（${result.latency_ms} ms）`,
          });
        } catch (error) {
          state.chat.messages.push({ role: "assistant", content: `调用失败：${error.message}` });
        } finally {
          state.chat.busy = false;
          renderBody();
        }
      };
      send.onclick = submit;
      if (input) {
        input.onkeydown = (event) => {
          if (event.key === "Enter" && !event.shiftKey) {
            event.preventDefault();
            submit();
          }
        };
      }
    }

    /* 数据集上传 */
    const upload = body.querySelector("#btnUploadDataset");
    if (upload) {
      upload.onclick = () => {
        const html = `
          <div class="form-row" style="margin-bottom:14px">
            <label>数据集名称（英文 / 数字）</label>
            <input id="dsName" placeholder="例如 my_alpaca_zh" />
          </div>
          <div class="form-row">
            <label>选择 JSON 文件（alpaca 格式：[{instruction, input, output}]）</label>
            <input id="dsFile" type="file" accept=".json,.jsonl" />
          </div>`;
        openModal("上传数据集", html, {
          okText: "上传",
          onOk: async (mask) => {
            const name = mask.querySelector("#dsName").value.trim();
            const file = mask.querySelector("#dsFile").files[0];
            if (!file) throw new Error("先选文件");
            const result = await api.devUploadDataset(file, name);
            toast(`已登记数据集 ${result.name}（${result.rows} 条）`);
            await loadData();
          },
        });
      };
    }
  }

  /* ------------------------------------------------------------ 数据加载 */

  async function loadData() {
    const [overview, datasets, models] = await Promise.all([
      api.devOverview(),
      api.devDatasets(),
      api.devModels(),
    ]);
    state.overview = overview;
    state.datasets = datasets;
    state.models = models;
    state.serve = overview.serve;
    if (!state.form) state.form = defaultForm();
  }

  async function loadJobs() {
    state.jobs = await api.devJobs({ limit: 30 });
  }

  async function loadAll() {
    await Promise.all([loadData(), loadJobs()]);
  }

  async function openDetail(id) {
    try {
      const detail = await api.devJob(id);
      const logData = await api.devJobLog(id, 160);
      state.detail = {
        id,
        name: detail.name,
        log_path: logData.path,
        log: logData.log,
        metrics: detail.metrics,
      };
      renderBody();
    } catch (error) {
      toast(error.message);
    }
  }

  async function pollTick() {
    try {
      const overview = await api.devOverview();
      state.overview = overview;
      state.serve = overview.serve;
      updateMetricsOnly();
      if (state.tab === "jobs") {
        await loadJobs();
        const signature = JSON.stringify(state.jobs.map((j) => [j.id, j.status, j.progress, j.loss, j.has_adapter]));
        if (state.detail) {
          const detail = await api.devJob(state.detail.id);
          const logData = await api.devJobLog(state.detail.id, 200);
          state.detail.metrics = detail.metrics;
          state.detail.log = logData.log;
          updateDetailInPlace();
        }
        if (signature !== state.jobsSignature) {
          state.jobsSignature = signature;
          renderBody();
        }
      } else if (state.tab === "infer") {
        const card = document.getElementById("serveCard");
        if (card) {
          const wrapper = document.createElement("div");
          wrapper.innerHTML = serveCard();
          card.replaceWith(wrapper.firstElementChild);
          bindBody(document.getElementById("devBody"));
        }
      }
    } catch (error) {
      /* 轮询失败不打扰用户，下一轮再试 */
    }
  }

  window.VIEWS.dev = {
    async render(root) {
      state.detail = null;
      state.jobsSignature = "";
      state.chat = { messages: [], busy: false };
      root.innerHTML = '<div class="card"><div class="card-body">正在连接 LLaMA Factory…</div></div>';
      try {
        await loadAll();
      } catch (error) {
        root.innerHTML = `<div class="table-wrap"><div class="table-empty">加载失败：${esc(error.message)}</div></div>`;
        return;
      }
      state.form = defaultForm();
      const container = document.createElement("div");
      container.className = "page";
      root.innerHTML = "";
      root.appendChild(container);
      shell(container);

      state.timer = setInterval(pollTick, 3000);
      window.onCleanup?.(() => {
        if (state.timer) clearInterval(state.timer);
        state.timer = null;
      });
    },
  };
})();
