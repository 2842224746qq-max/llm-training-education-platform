/* 视图：大模型应用 —— 文本调试 / 语音（ASR+TTS）/ 视觉 / 全模态 / 调用记录 */
(function () {
  const I = window.ICONS;

  window.VIEWS = window.VIEWS || {};

  /* 温度翻译成学生看得懂的话，避免“0.7 是什么”卡住课堂 */
  const TONE_LABELS = [
    [0.3, "严谨", "只给最稳妥的答案，适合定义、公式"],
    [0.7, "平衡", "兼顾准确与表达，适合多数课堂问答"],
    [1.1, "活跃", "说法更丰富，适合案例、头脑风暴"],
    [2.1, "发散", "跳跃性很强，可能出现不相关内容"],
  ];
  const toneOf = (t) => TONE_LABELS.find(([max]) => t <= max) || TONE_LABELS[3];

  const DEFAULT_SYSTEM = "你是面向院校学生的助教，用简洁中文回答，必要时给出示例。";

  const state = {
    tab: "text",
    /* 文本调试 */
    temperature: 0.7,
    maxTokens: 512,
    system: DEFAULT_SYSTEM,
    model: "",
    models: [],
    sessions: [],
    sessionId: null,
    messages: [],
    busy: false,
    showSystem: false,
    /* 语音 */
    voices: [],
    voiceReady: false,
    asrTask: null,
    asrPoller: null,
    ttsUrl: "",
    ttsText: "用一句话介绍大模型教学平台。",
    ttsVoice: "xiaoyan",
    /* 视觉 / 全模态 */
    visionKey: "",
    visionUrl: "",
    visionReply: null,
    omniKey: "",
    omniKind: "image",
    omniReply: null,
    mediaConfigured: false,
    /* 元信息 */
    backend: null,
    storage: null,
  };

  const esc = (s) => escapeHtml(s == null ? "" : String(s));
  const fmtMs = (ms) => (ms ? `${ms} ms` : "-");

  function reset() {
    state.tab = "text";
    state.sessions = [];
    state.sessionId = null;
    state.messages = [];
    state.busy = false;
    state.voiceReady = false;
    state.voices = [];
    state.asrTask = null;
    state.ttsUrl = "";
    state.visionKey = state.visionUrl = "";
    state.visionReply = null;
    state.omniKey = "";
    state.omniReply = null;
    state.models = [];
  }

  /* ------------------------------------------------ 文本调试 */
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

  function modelOptions() {
    if (!state.models.length) {
      return `<option value="">${esc(state.model || "qwen-plus")}</option>`;
    }
    return state.models
      .map((id) => `<option value="${esc(id)}" ${id === state.model ? "selected" : ""}>${esc(id)}</option>`)
      .join("");
  }

  function renderText(root) {
    const tone = toneOf(state.temperature);
    const backend = state.backend || {};
    const providerText =
      backend.backend_provider === "mock"
        ? "演示引擎（未接入真实模型）"
        : `${backend.backend_provider === "dashscope" ? "阿里云百炼" : backend.backend_provider} · ${backend.backend_model}`;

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
            <div class="muted tiny" style="margin-top:6px">可用模型 ${state.models.length} 个</div>
          </div>
        </aside>

        <section class="chat-main card">
          <div class="chat-head">
            <div>
              <h3>文本模型调试</h3>
              <p class="muted">系统提示词 + 采样参数，看得见的差异</p>
            </div>
            <div class="head-tools">
              <select id="modelSel" class="chat-select" title="模型自选">${modelOptions()}</select>
              <button class="btn btn-sm" id="toggleSystem">${state.showSystem ? "收起" : "系统提示词"}</button>
            </div>
          </div>

          ${
            state.showSystem
              ? `<div class="system-box">
                   <label class="tiny muted">系统提示词（System Prompt）——决定模型的角色与口吻</label>
                   <textarea id="systemText" rows="3" placeholder="${esc(DEFAULT_SYSTEM)}">${esc(state.system)}</textarea>
                   <div class="quick-row" style="justify-content:flex-start;margin-top:8px">
                     ${["你是严谨的数学老师，只给推导步骤", "你是诗人，用比喻解释技术概念", "你是助教，回答不超过 80 字"]
                       .map((p) => `<button class="quick-chip" data-sys="${esc(p)}">${esc(p)}</button>`)
                       .join("")}
                   </div>
                 </div>`
              : ""
          }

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
                               <span class="muted">${esc(m.provider)} · ${fmtMs(m.latency_ms)} · ${m.prompt_tokens || 0}+${m.completion_tokens || 0} tokens</span>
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

    root.querySelector("#toggleSystem").onclick = () => {
      state.showSystem = !state.showSystem;
      const sys = root.querySelector("#systemText");
      if (state.showSystem && sys) sys.focus();
      else if (!state.showSystem && sys) state.system = sys.value;
      renderText(root);
    };
    const systemBox = root.querySelector("#systemText");
    if (systemBox) systemBox.oninput = (e) => (state.system = e.target.value);
    root.querySelectorAll("[data-sys]").forEach((el) => {
      el.onclick = () => {
        state.system = el.dataset.sys;
        renderText(root);
      };
    });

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
    root.querySelector("#modelSel").onchange = (e) => (state.model = e.target.value);

    root.querySelector("#newChat").onclick = () => {
      state.sessionId = null;
      state.messages = [];
      renderText(root);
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
          renderText(root);
          toast("已删除对话");
        } catch (err) {
          toast(err.message);
        }
      };
    });
    root.querySelectorAll("[data-fb]").forEach((el) => {
      el.onclick = async () => {
        try {
          await api.chatFeedback(parseInt(el.dataset.log, 10), parseInt(el.dataset.fb, 10));
          toast("评分已记录");
          if (state.sessionId) await loadSession(root, state.sessionId);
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
      renderText(root);
      const node = root.querySelector("#chatBody");
      node.insertAdjacentHTML(
        "beforeend",
        '<div class="msg msg-bot"><div class="msg-avatar">AI</div><div class="msg-main"><div class="msg-body muted">正在生成…</div></div></div>'
      );
      node.scrollTop = node.scrollHeight;
      try {
        const res = await api.chatSend({
          message: text,
          session_id: state.sessionId,
          model: state.model || "",
          system: state.system,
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
          prompt_tokens: res.prompt_tokens,
          completion_tokens: res.completion_tokens,
          feedback: 0,
        });
        state.sessions = (await api.chatSessions()).items;
      } catch (err) {
        state.messages.push({ role: "assistant", content: "调用失败：" + err.message });
      } finally {
        state.busy = false;
        renderText(root);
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
    renderText(root);
  }

  /* ------------------------------------------------ 语音 */
  function ttsLabel(tts) {
    if (!tts.configured) return "未配置语音合成";
    if (tts.provider === "dashscope-tts") return `百炼 · ${tts.model || "qwen3-tts-flash"}`;
    if (tts.provider === "xfyun-tts") return "讯飞 · 在线合成";
    return tts.provider || "语音合成";
  }

  function renderSpeech(root) {
    const asr = state.voiceAssr || {};
    const task = state.asrTask;
    const voiceOpts = state.voices
      .map(
        (v) =>
          `<option value="${esc(v.vcn)}" ${v.vcn === state.ttsVoice ? "selected" : ""}>${esc(v.name)}（${esc(v.style)}）</option>`
      )
      .join("");

    root.innerHTML = `
      <div class="grid-2">
        <div class="card">
          <div class="card-head">
            <span class="icon">${I.monitor}</span>
            <h3>语音识别 ASR</h3>
            <span class="status-tag ${asr.configured ? "" : "warn"}">${asr.configured ? "讯飞 · 录音文件转写" : "未配置讯飞密钥"}</span>
          </div>
          <div class="card-body">
            <p class="entry-desc">
              上传录音（讯飞标准版支持 wav / mp3 / m4a / flac / pcm），文件先经 OSS 中转，
              再提交异步转写任务，完成后取回文本。
            </p>
            <div class="row-gap">
              <input type="file" id="asrFile" accept="audio/*" />
              <button class="btn btn-primary" id="asrBtn">上传并转写</button>
            </div>
            ${
              task
                ? `<div class="result-box">
                     <div class="result-head">
                       <b>${esc(task.filename)}</b>
                       <span class="status-tag ${task.status === "4" ? "" : "warn"}">${esc(task.status_text || task.status)}</span>
                     </div>
                     ${
                       task.text
                         ? `<div class="result-text" id="asrText">${esc(task.text)}</div>
                            <div class="row-gap">
                              <button class="btn btn-sm" id="asrToChat">送去文本对话</button>
                              <button class="btn btn-sm" id="asrSpeak">朗读这段文字</button>
                            </div>`
                         : `<p class="muted tiny">${
                             task.status === "unconfigured"
                               ? "在 backend/.env 填 PLATFORM_XFYUN_APP_ID / PLATFORM_XFYUN_SECRET_KEY 后即可转写，当前文件已存好"
                               : "转写中，页面会自动刷新…"
                           }</p>`
                     }
                   </div>`
                : ""
            }
          </div>
        </div>

        <div class="card">
          <div class="card-head">
            <span class="icon">${I.cloud}</span>
            <h3>语音合成 TTS</h3>
            <span class="status-tag ${(state.voiceTts || {}).configured ? "" : "warn"}">
              ${ttsLabel(state.voiceTts || {})}
            </span>
          </div>
          <div class="card-body">
            <label class="tiny muted">音色库（更多音色可在讯飞控制台下载后按编码使用）</label>
            <div class="row-gap">
              <select id="ttsVoice" class="chat-select" style="flex:1">${voiceOpts}</select>
              <input id="ttsCustom" class="input-sm" placeholder="自定义 vcn" />
            </div>
            <textarea id="ttsText" rows="3" style="margin-top:12px">${esc(state.ttsText)}</textarea>
            <div class="chat-params" style="padding:12px 0;background:transparent">
              <div class="param">
                <label>语速 <b id="speedVal">50</b></label>
                <input type="range" id="speedRange" min="0" max="100" value="50" />
              </div>
              <div class="param">
                <label>音调 <b id="pitchVal">50</b></label>
                <input type="range" id="pitchRange" min="0" max="100" value="50" />
              </div>
            </div>
            <div class="row-gap">
              <button class="btn btn-primary" id="ttsBtn">合成语音</button>
              <span class="muted tiny" id="ttsHint"></span>
            </div>
            ${state.ttsUrl ? `<audio controls src="${esc(state.ttsUrl)}" style="width:100%;margin-top:12px"></audio>` : ""}
          </div>
        </div>
      </div>`;

    root.querySelector("#asrBtn").onclick = async () => {
      const input = root.querySelector("#asrFile");
      const file = input.files && input.files[0];
      if (!file) return toast("请先选择音频文件");
      const durationMs = await probeDuration(file);
      const btn = root.querySelector("#asrBtn");
      btn.disabled = true;
      btn.textContent = "上传中…";
      try {
        state.asrTask = await api.transcribe(file, durationMs);
        renderSpeech(root);
        pollAsr(root, state.asrTask.id);
      } catch (err) {
        toast(err.message);
        btn.disabled = false;
        btn.textContent = "上传并转写";
      }
    };

    const toChat = root.querySelector("#asrToChat");
    if (toChat)
      toChat.onclick = () => {
        state.tab = "text";
        state.messages.push({ role: "user", content: root.querySelector("#asrText").textContent });
        paint(root);
      };
    const speak = root.querySelector("#asrSpeak");
    if (speak)
      speak.onclick = () => {
        state.ttsText = root.querySelector("#asrText").textContent;
        renderSpeech(root);
        toast("已填到合成文本框");
      };

    root.querySelector("#speedRange").oninput = (e) => {
      root.querySelector("#speedVal").textContent = e.target.value;
    };
    root.querySelector("#pitchRange").oninput = (e) => {
      root.querySelector("#pitchVal").textContent = e.target.value;
    };
    root.querySelector("#ttsBtn").onclick = async () => {
      const text = root.querySelector("#ttsText").value;
      const custom = root.querySelector("#ttsCustom").value.trim();
      const vcn = custom || root.querySelector("#ttsVoice").value;
      if (!text.trim()) return toast("请先输入要合成的文字");
      const btn = root.querySelector("#ttsBtn");
      btn.disabled = true;
      root.querySelector("#ttsHint").textContent = "合成中…";
      try {
        const res = await api.tts({
          text,
          vcn,
          speed: parseInt(root.querySelector("#speedRange").value, 10),
          pitch: parseInt(root.querySelector("#pitchRange").value, 10),
        });
        if (res.status !== "ok") {
          root.querySelector("#ttsHint").textContent = res.message || "合成失败";
        } else {
          state.ttsUrl = res.url;
          state.ttsText = text;
          renderSpeech(root);
          toast("合成完成");
        }
      } catch (err) {
        root.querySelector("#ttsHint").textContent = err.message;
      } finally {
        btn.disabled = false;
      }
    };
  }

  function probeDuration(file) {
    return new Promise((resolve) => {
      const audio = document.createElement("audio");
      audio.preload = "metadata";
      audio.onloadedmetadata = () => {
        const d = isFinite(audio.duration) ? audio.duration * 1000 : 0;
        URL.revokeObjectURL(audio.src);
        resolve(d);
      };
      audio.onerror = () => resolve(0);
      audio.src = URL.createObjectURL(file);
    });
  }

  function pollAsr(root, id) {
    clearTimeout(state.asrPoller);
    state.asrPoller = setTimeout(async () => {
      try {
        const task = await api.voiceTask(id);
        state.asrTask = task;
        if (["4", "9", "error", "unconfigured"].includes(task.status)) {
          renderSpeech(root);
          return;
        }
        renderSpeech(root);
        pollAsr(root, id);
      } catch (err) {
        toast(err.message);
      }
    }, 2500);
  }

  /* ------------------------------------------------ 视觉 / 全模态 */
  function mediaCard(kind) {
    const isVision = kind === "vision";
    const reply = isVision ? state.visionReply : state.omniReply;
    const key = isVision ? state.visionKey : state.omniKey;
    const title = isVision ? "视觉模型" : "全模态模型";
    const model = isVision
      ? (state.mediaStatus || {}).vision_model
      : (state.mediaStatus || {}).omni_model;
    return `
      <div class="card">
        <div class="card-head">
          <span class="icon">${I.search}</span>
          <h3>${title}</h3>
          <span class="status-tag ${(state.mediaStatus || {}).configured ? "" : "warn"}">${esc(model || "-")}</span>
        </div>
        <div class="card-body">
          <p class="entry-desc">
            文件先上传到 ${state.storage && state.storage.storage === "oss" ? "阿里云 OSS" : "本地存储（未配置 OSS，小文件内联给模型）"}，
            再把地址交给云端模型。
          </p>
          ${
            isVision
              ? ""
              : `<div class="row-gap" style="margin-bottom:10px">
                   ${["image", "audio", "video"]
                     .map(
                       (k) =>
                         `<button class="chip ${state.omniKind === k ? "on" : ""}" data-kind="${k}">${
                           k === "image" ? "图片" : k === "audio" ? "音频" : "视频"
                         }</button>`
                     )
                     .join("")}
                 </div>`
          }
          <div class="row-gap">
            <input type="file" id="${kind}File" ${isVision ? 'accept="image/*"' : ""} />
            ${key ? '<span class="status-tag">已上传</span>' : ""}
          </div>
          <textarea id="${kind}Prompt" rows="2" placeholder="${
            isVision ? "例如：这张图里的图表说明了什么趋势？" : "例如：描述你看到的画面"
          }" style="margin-top:10px"></textarea>
          <div class="row-gap" style="margin-top:10px">
            <button class="btn btn-primary" id="${kind}Btn">开始理解</button>
            <span class="muted tiny" id="${kind}Hint"></span>
          </div>
          ${
            reply
              ? `<div class="result-box">
                   <div class="result-head">
                     <b>${esc(reply.model)}</b>
                     <span class="muted tiny">${esc(reply.provider)} · ${fmtMs(reply.latency_ms)}</span>
                   </div>
                   <div class="result-text">${esc(reply.reply || reply.message)}</div>
                 </div>`
              : ""
          }
        </div>
      </div>`;
  }

  function renderVision(root) {
    root.innerHTML = `<div class="grid-2">${mediaCard("vision")}${mediaCard("vision-preview")}</div>`;
    // 视觉页只留一张卡：右栏放模型参数说明，避免空白
    root.innerHTML = `
      <div class="grid-2">
        ${mediaCard("vision")}
        <div class="card">
          <div class="card-head"><span class="icon">${I.book}</span><h3>教学用法</h3></div>
          <div class="card-body">
            <p class="entry-desc" style="line-height:2">
              1. 上传神经网络结构图，让学生对比模型解读与课本描述；<br />
              2. 上传论文里的实验结果图，练习"看图说话"；<br />
              3. 上传错题照片，让模型定位错误步骤；<br />
              4. 同一张图换不同提示词，观察回答粒度变化。
            </p>
            <p class="muted tiny">当前模型：${esc((state.mediaStatus || {}).vision_model || "-")}</p>
          </div>
        </div>
      </div>`;
    bindMedia(root, "vision");
  }

  function renderOmni(root) {
    root.innerHTML = `
      <div class="grid-2">
        ${mediaCard("omni")}
        <div class="card">
          <div class="card-head"><span class="icon">${I.cloud}</span><h3>它和视觉模型的区别</h3></div>
          <div class="card-body">
            <p class="entry-desc" style="line-height:2">
              视觉模型只吃图片；全模态能吃图片、音频、视频，并统一用自然语言回答。<br />
              课堂上可以做"同一段讲解，图、音、视频三种输入谁更准"的对比实验。
            </p>
            <p class="muted tiny">当前模型：${esc((state.mediaStatus || {}).omni_model || "-")}</p>
          </div>
        </div>
      </div>`;
    bindMedia(root, "omni");
  }

  function bindMedia(root, kind) {
    root.querySelectorAll("[data-kind]").forEach((el) => {
      el.onclick = () => {
        state.omniKind = el.dataset.kind;
        renderOmni(root);
      };
    });

    const fileInput = root.querySelector(`#${kind}File`);
    if (fileInput)
      fileInput.onchange = async () => {
        const file = fileInput.files[0];
        if (!file) return;
        const hint = root.querySelector(`#${kind}Hint`);
        hint.textContent = "上传中…";
        try {
          const res = await api.uploadFile(file);
          if (kind === "vision") state.visionKey = res.key;
          else state.omniKey = res.key;
          hint.textContent = `已上传（${Math.round(res.size / 1024)} KB · ${res.storage}）`;
        } catch (err) {
          hint.textContent = err.message;
        }
      };

    const btn = root.querySelector(`#${kind}Btn`);
    btn.onclick = async () => {
      const key = kind === "vision" ? state.visionKey : state.omniKey;
      if (!key) return toast("请先选择并上传文件");
      const prompt = root.querySelector(`#${kind}Prompt`).value;
      const hint = root.querySelector(`#${kind}Hint`);
      btn.disabled = true;
      hint.textContent = "调用中…";
      try {
        const body = { prompt, file_key: key, media_kind: state.omniKind };
        const res = kind === "vision" ? await api.vision(body) : await api.omni(body);
        if (kind === "vision") state.visionReply = res;
        else state.omniReply = res;
        kind === "vision" ? renderVision(root) : renderOmni(root);
      } catch (err) {
        hint.textContent = err.message;
        btn.disabled = false;
      }
    };
  }

  /* ------------------------------------------------ 调用记录 */
  async function renderLogs(root) {
    const [chat, tasks] = await Promise.all([api.chatLogs(20), api.voiceTasks(10)]);
    root.innerHTML = `
      <div class="card mb-18">
        <div class="card-head">
          <span class="icon">${I.book}</span>
          <h3>文本调用记录</h3>
          <span class="muted tiny">最近 20 次，可用于课后分析参数对输出长度的影响</span>
        </div>
        <div class="card-body" style="padding-top:12px">
          ${
            chat.items.length
              ? `<table class="table">
                   <thead><tr>
                     <th>时间</th><th>模型</th><th>后端</th><th>温度</th>
                     <th>提问字数</th><th>回复字数</th><th>耗时</th><th>Tokens</th>
                   </tr></thead>
                   <tbody>
                     ${chat.items
                       .map(
                         (r) => `<tr>
                           <td class="muted">${formatDate(r.created_at)}</td>
                           <td>${esc(r.model)}</td>
                           <td>${esc(r.provider)}</td>
                           <td>${r.temperature.toFixed(1)}</td>
                           <td>${r.prompt_chars}</td>
                           <td>${r.reply_chars}</td>
                           <td>${fmtMs(r.latency_ms)}</td>
                           <td class="muted">${r.prompt_tokens} / ${r.completion_tokens}</td>
                         </tr>`
                       )
                       .join("")}
                   </tbody>
                 </table>`
              : '<div class="empty-state">还没有调用记录，先去文本调试问一个问题</div>'
          }
        </div>
      </div>
      <div class="card">
        <div class="card-head">
          <span class="icon">${I.monitor}</span>
          <h3>语音转写记录</h3>
        </div>
        <div class="card-body" style="padding-top:12px">
          ${
            tasks.items.length
              ? `<table class="table">
                   <thead><tr><th>时间</th><th>文件</th><th>存储</th><th>状态</th><th>文本</th></tr></thead>
                   <tbody>
                     ${tasks.items
                       .map(
                         (t) => `<tr>
                           <td class="muted">${formatDate(t.created_at)}</td>
                           <td>${esc(t.filename)}</td>
                           <td class="muted">${esc(t.storage)}</td>
                           <td>${esc(t.status_text || t.status)}</td>
                           <td class="muted">${esc((t.text || "").slice(0, 40))}</td>
                         </tr>`
                       )
                       .join("")}
                   </tbody>
                 </table>`
              : '<div class="empty-state">还没有语音任务</div>'
          }
        </div>
      </div>`;
  }

  /* ------------------------------------------------ 骨架 */
  const TABS = [
    ["text", "文本调试"],
    ["speech", "语音模型"],
    ["vision", "视觉模型"],
    ["omni", "全模态"],
    ["logs", "调用记录"],
  ];

  function paint(root) {
    root.querySelectorAll("#appTabs .tab").forEach((b) => {
      b.classList.toggle("active", b.dataset.tab === state.tab);
    });
    const pane = root.querySelector("#appPane");
    pane.innerHTML = "";
    if (state.tab === "text") renderText(pane);
    else if (state.tab === "speech") renderSpeech(pane);
    else if (state.tab === "vision") renderVision(pane);
    else if (state.tab === "omni") renderOmni(pane);
    else renderLogs(pane);
  }

  window.VIEWS.apps = {
    async render(root) {
      root.innerHTML = `
        <h2 class="section-title">大模型应用</h2>
        <div class="tabs" id="appTabs">
          ${TABS.map(
            ([k, label]) =>
              `<button class="tab ${state.tab === k ? "active" : ""}" data-tab="${k}">${label}</button>`
          ).join("")}
        </div>
        <div id="appPane"><div class="empty-state">加载中…</div></div>`;

      root.querySelectorAll("#appTabs .tab").forEach((b) => {
        b.onclick = () => {
          state.tab = b.dataset.tab;
          paint(root);
        };
      });

      try {
        const [models, available, sessions, voiceStatus, voices, media, storageIn] =
          await Promise.all([
            api.chatModels(),
            api.chatAvailableModels(),
            api.chatSessions(),
            api.voiceStatus(),
            api.voiceList(),
            api.mediaStatus(),
            api.fileStatus(),
          ]);
        state.backend = models;
        state.models = available.items;
        if (!state.model) state.model = available.default;
        state.sessions = sessions.items;
        state.voiceAssr = voiceStatus.asr;
        state.voiceTts = voiceStatus.tts;
        state.voices = voices.items;
        state.mediaStatus = media;
        state.storage = storageIn;
      } catch (err) {
        toast(err.message);
      }

      paint(root);
    },
  };

  window.__resetAppsState = reset;
})();
