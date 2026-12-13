/* 视图：大模型应用（对话体验中心 + 模型广场） */
(function () {
  const I = window.ICONS;

  window.VIEWS = window.VIEWS || {};

  /* 温度值翻译成学生看得懂的话，避免“0.7 是什么”卡住课堂 */
  const TONE_LABELS = [
    [0.3, "严谨", "只给最稳妥的答案，适合定义、公式"],
    [0.7, "平衡", "兼顾准确与表达，适合多数课堂问答"],
    [1.1, "活跃", "说法更丰富，适合案例、头脑风暴"],
    [2.1, "发散", "跳跃性很强，可能出现不相关内容"],
  ];

  const toneOf = (t) => TONE_LABELS.find(([max]) => t <= max) || TONE_LABELS[3];

  const state = {
    models: null,
    sessions: [],
    sessionId: null,
    messages: [],
    tab: "chat",
    busy: false,
  };

  function reset() {
    state.models = null;
    state.sessions = [];
    state.sessionId = null;
    state.messages = [];
    state.tab = "chat";
    state.busy = false;
  }

  const esc = (s) => escapeHtml(s == null ? "" : String(s));

  function bubble(role, content, meta) {
    const isUser = role === "user";
    return `
      <div class="msg ${isUser ? "msg-user" : "msg-bot"}">
        <div class="msg-avatar">${isUser ? "我" : "AI"}</div>
        <div class="msg-main">
          <div class="msg-body">${esc(content).replace(/\n/g, "<br />")}</div>
          ${meta || ""}
        </div>
      </div>`;
  }

  function renderChat(root) {
    const backend = state.models;
    const tone = toneOf(state.temperature);
    const names = { dashscope: "阿里云百炼", openai: "在线接口", ollama: "本机 Ollama" };
    const providerText =
      backend.backend_provider === "mock"
        ? "演示引擎（未接入真实模型）"
        : `${names[backend.backend_provider] || backend.backend_provider} · ${backend.backend_model}`;

    root.innerHTML = `
      <div class="chat-layout">
        <aside class="chat-side">
          <button class="btn btn-primary btn-block" id="newChat">＋ 新建对话</button>
          <div class="side-label">历史对话</div>
          <div class="side-list">
            ${
              state.sessions.length
                ? state.sessions
                    .map(
                      (s) => `
              <div class="side-item ${s.id === state.sessionId ? "active" : ""}" data-sid="${s.id}">
                <span class="side-title">${esc(s.title)}</span>
                <button class="side-del" data-del="${s.id}" title="删除">×</button>
              </div>`
                    )
                    .join("")
                : '<p class="muted side-empty">还没有对话</p>'
            }
          </div>
          <div class="side-foot">
            <div class="muted">当前后端</div>
            <div class="backend-tag ${backend.backend_online ? "ok" : "warn"}">${esc(providerText)}</div>
          </div>
        </aside>

        <section class="chat-main card">
          <div class="chat-head">
            <div>
              <h3>对话体验中心</h3>
              <p class="muted">调参数、看效果，理解温度与上下文如何影响回答</p>
            </div>
            <select id="modelSel" class="chat-select">
              ${state.models.items
                .filter((m) => m.kind !== "agent")
                .map(
                  (m) =>
                    `<option value="${m.id}" ${m.id === state.model ? "selected" : ""}>${esc(m.name)}</option>`
                )
                .join("")}
            </select>
          </div>

          <div class="chat-body" id="chatBody">
            ${
              state.messages.length
                ? state.messages
                    .map((m) =>
                      bubble(
                        m.role,
                        m.content,
                        m.role === "assistant" && m.logId
                          ? `<div class="msg-meta">
                               <span class="muted">${esc(m.provider)} · ${m.latency_ms || 0} ms</span>
                               <button class="thumb ${m.feedback === 1 ? "on" : ""}" data-fb="1" data-log="${m.logId}">👍</button>
                               <button class="thumb ${m.feedback === -1 ? "on" : ""}" data-fb="-1" data-log="${m.logId}">👎</button>
                             </div>`
                          : ""
                      )
                    )
                    .join("")
                : `<div class="chat-welcome">
                     <div class="welcome-emoji">${I.monitor}</div>
                     <h4>试试问一个问题</h4>
                     <p class="muted">例如：用生活中的例子解释什么是大模型的温度参数</p>
                     <div class="quick-row">
                       ${["什么是提示词工程？", "解释一下 RAG 的原理", "大模型为什么会“幻觉”？"]
                         .map((q) => `<button class="quick-chip" data-q="${esc(q)}">${esc(q)}</button>`)
                         .join("")}
                     </div>
                   </div>`
            }
          </div>

          <div class="chat-params">
            <div class="param">
              <label>创意度 <b id="tempVal">${state.temperature.toFixed(1)}</b>
                <span class="param-hint" id="tempHint">${tone[1]}</span>
              </label>
              <input type="range" id="tempRange" min="0" max="2" step="0.1" value="${state.temperature}" />
              <span class="muted tiny" id="tempDesc">${tone[2]}</span>
            </div>
            <div class="param">
              <label>生成长度 <b id="lenVal">${state.maxTokens}</b></label>
              <input type="range" id="lenRange" min="128" max="2048" step="128" value="${state.maxTokens}" />
              <span class="muted tiny">越长越耗算力，课堂上建议 512 以内</span>
            </div>
          </div>

          <div class="chat-input">
            <textarea id="chatText" rows="2" placeholder="输入问题，Enter 发送，Shift+Enter 换行"></textarea>
            <button class="btn btn-primary" id="sendBtn" ${state.busy ? "disabled" : ""}>
              ${state.busy ? "生成中…" : "发送"}
            </button>
          </div>
        </section>
      </div>`;

    const body = root.querySelector("#chatBody");
    body.scrollTop = body.scrollHeight;

    root.querySelector("#tempRange").oninput = (e) => {
      const t = parseFloat(e.target.value);
      state.temperature = t;
      const tn = toneOf(t);
      root.querySelector("#tempVal").textContent = t.toFixed(1);
      root.querySelector("#tempHint").textContent = tn[1];
      root.querySelector("#tempDesc").textContent = tn[2];
    };
    root.querySelector("#lenRange").oninput = (e) => {
      state.maxTokens = parseInt(e.target.value, 10);
      root.querySelector("#lenVal").textContent = state.maxTokens;
    };
    root.querySelector("#modelSel").onchange = (e) => {
      state.model = e.target.value;
    };

    root.querySelector("#newChat").onclick = () => {
      state.sessionId = null;
      state.messages = [];
      renderChat(root);
      root.querySelector("#chatText").focus();
    };

    root.querySelectorAll("[data-sid]").forEach((el) => {
      el.onclick = async (e) => {
        if (e.target.dataset.del) return;
        await loadSession(root, parseInt(el.dataset.sid, 10));
      };
    });

    root.querySelectorAll("[data-del]").forEach((el) => {
      el.onclick = async (e) => {
        e.stopPropagation();
        const id = parseInt(el.dataset.del, 10);
        try {
          await api.chatDeleteSession(id);
          state.sessions = state.sessions.filter((s) => s.id !== id);
          if (state.sessionId === id) {
            state.sessionId = null;
            state.messages = [];
          }
          renderChat(root);
          toast("已删除对话");
        } catch (err) {
          toast(err.message);
        }
      };
    });

    root.querySelectorAll("[data-fb]").forEach((el) => {
      el.onclick = async () => {
        const value = parseInt(el.dataset.fb, 10);
        try {
          await api.chatFeedback(parseInt(el.dataset.log, 10), value);
          toast(value > 0 ? "已记录为有帮助" : "已记录为需要改进");
          await loadSession(root, state.sessionId);
        } catch (err) {
          toast(err.message);
        }
      };
    });

    root.querySelectorAll("[data-q]").forEach((el) => {
      el.onclick = () => {
        const box = root.querySelector("#chatText");
        box.value = el.dataset.q;
        box.focus();
      };
    });

    const box = root.querySelector("#chatText");
    box.onkeydown = (e) => {
      if (e.key === "Enter" && !e.shiftKey) {
        e.preventDefault();
        send();
      }
    };
    root.querySelector("#sendBtn").onclick = send;

    async function send() {
      const text = box.value.trim();
      if (!text || state.busy) return;
      state.busy = true;
      state.messages.push({ role: "user", content: text });
      renderChat(root);
      const node = root.querySelector("#chatBody");
      node.insertAdjacentHTML("beforeend", '<div class="msg msg-bot" id="pending"><div class="msg-avatar">AI</div><div class="msg-main"><div class="msg-body muted">正在生成…</div></div></div>');
      node.scrollTop = node.scrollHeight;
      try {
        const res = await api.chatSend({
          message: text,
          session_id: state.sessionId,
          model: state.model,
          temperature: state.temperature,
          max_tokens: state.maxTokens,
        });
        state.sessionId = res.session_id;
        state.messages.push({
          role: "assistant",
          content: res.reply,
          logId: res.log_id,
          provider: res.provider,
          latency_ms: res.latency_ms,
          feedback: 0,
        });
        state.sessions = await api.chatSessions().then((r) => r.items);
      } catch (err) {
        state.messages.push({ role: "assistant", content: "调用失败：" + err.message });
      } finally {
        state.busy = false;
        renderChat(root);
      }
    }
  }

  async function loadSession(root, id) {
    const data = await api.chatMessages(id);
    state.sessionId = id;
    state.messages = data.items.map((m) => ({
      role: m.role,
      content: m.content,
      provider: m.provider,
      feedback: 0,
    }));
    renderChat(root);
  }

  function renderPlaza(root) {
    const backend = state.models;
    const kindText = { text: "文本", vision: "视觉", agent: "智能体" };
    root.innerHTML = `
      <div class="plaza-hint card">
        <div>
          <b>当前生效后端：</b>${esc(backend.backend_model)}（${esc(backend.backend_provider)}）
          ${backend.backend_online ? '· <span class="status-tag">已配置，按次调用</span>' : '· <span class="status-tag warn">未接入真实模型，回复来自演示引擎</span>'}
        </div>
        <p class="muted" style="margin:8px 0 0">
          默认走阿里云百炼（DashScope）的免费额度，模型 ${esc(backend.backend_model)}；
          额度用尽或网络不通时自动降级到演示引擎，每次调用实际由哪个后端完成，以「调用记录」里的后端字段为准。
        </p>
      </div>
      <div class="grid-3 mt-18">
        ${backend.items
          .map(
            (m) => `
          <div class="card entry-card model-card">
            <div class="card-head">
              <span class="icon">${I.monitor}</span>
              <h3>${esc(m.name)}</h3>
              <span class="status-tag ${m.priority.includes("3") ? "warn" : ""}">${esc(m.priority)}</span>
            </div>
            <div class="card-body">
              <p class="entry-desc">${esc(m.summary)}</p>
              <div class="tag-row">
                <span class="chip chip-static">${esc(kindText[m.kind] || m.kind)}</span>
                <span class="chip chip-static">${esc(m.params)}</span>
                <span class="chip chip-static">${esc(m.provider)}</span>
              </div>
              <p class="muted tiny" style="margin-top:10px">适用：${m.scenes.map(esc).join("、")}</p>
            </div>
          </div>`
          )
          .join("")}
      </div>`;
  }

  async function renderLogs(root) {
    const data = await api.chatLogs(20);
    root.innerHTML = `
      <div class="card">
        <div class="card-head">
          <span class="icon">${I.book}</span>
          <h3>调用记录</h3>
          <span class="muted tiny">最近 20 次，可用于课后分析参数对输出长度的影响</span>
        </div>
        <div class="card-body" style="padding-top:12px">
          ${
            data.items.length
              ? `<table class="table">
                   <thead>
                     <tr>
                       <th>时间</th><th>模型</th><th>后端</th><th>温度</th>
                       <th>提问字数</th><th>回复字数</th><th>耗时</th><th>Tokens</th>
                     </tr>
                   </thead>
                   <tbody>
                     ${data.items
                       .map(
                         (r) => `
                       <tr>
                         <td class="muted">${formatDate(r.created_at)}</td>
                         <td>${esc(r.model)}</td>
                         <td>${esc(r.provider)}</td>
                         <td>${r.temperature.toFixed(1)}</td>
                         <td>${r.prompt_chars}</td>
                         <td>${r.reply_chars}</td>
                         <td>${r.latency_ms ? r.latency_ms + " ms" : "-"}</td>
                         <td class="muted">${r.prompt_tokens} / ${r.completion_tokens}</td>
                       </tr>`
                       )
                       .join("")}
                   </tbody>
                 </table>`
              : '<div class="empty-state">还没有调用记录，先去对话页问一个问题</div>'
          }
        </div>
      </div>`;
  }

  window.VIEWS.apps = {
    async render(root) {
      if (!state.models) {
        state.temperature = 0.7;
        state.maxTokens = 512;
        state.model = "text-chat";
      }
      const [models, sessions] = await Promise.all([api.chatModels(), api.chatSessions()]);
      state.models = models;
      state.sessions = sessions.items;
      if (!state.model) state.model = models.items[0].id;

      const shell = `
        <h2 class="section-title">大模型应用</h2>
        <div class="tabs" id="appTabs">
          <button class="tab ${state.tab === "chat" ? "active" : ""}" data-tab="chat">对话体验</button>
          <button class="tab ${state.tab === "plaza" ? "active" : ""}" data-tab="plaza">模型广场</button>
          <button class="tab ${state.tab === "logs" ? "active" : ""}" data-tab="logs">调用记录</button>
        </div>
        <div id="appPane"></div>`;

      root.innerHTML = shell;
      const pane = root.querySelector("#appPane");

      const paint = async () => {
        root.querySelectorAll("#appTabs .tab").forEach((b) => {
          b.classList.toggle("active", b.dataset.tab === state.tab);
        });
        pane.innerHTML = "";
        if (state.tab === "chat") renderChat(pane);
        else if (state.tab === "plaza") renderPlaza(pane);
        else await renderLogs(pane);
      };

      root.querySelectorAll("#appTabs .tab").forEach((b) => {
        b.onclick = () => {
          state.tab = b.dataset.tab;
          paint();
        };
      });

      await paint();
    },
  };

  window.__resetAppsState = reset;
})();
