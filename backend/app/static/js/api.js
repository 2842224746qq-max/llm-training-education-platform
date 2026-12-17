/* 与后端约定的轻量 API 封装 */
const TOKEN_KEY = "lpt_token";
const USER_KEY = "lpt_user";

const Auth = {
  get token() {
    return localStorage.getItem(TOKEN_KEY) || "";
  },
  get user() {
    try {
      return JSON.parse(localStorage.getItem(USER_KEY) || "null");
    } catch {
      return null;
    }
  },
  save(token, user) {
    localStorage.setItem(TOKEN_KEY, token);
    localStorage.setItem(USER_KEY, JSON.stringify(user));
  },
  clear() {
    localStorage.removeItem(TOKEN_KEY);
    localStorage.removeItem(USER_KEY);
  },
};


/* FastAPI 的参数校验错误是数组，直接拼成一句人话，不然只有一个“参数校验失败” */
const FIELD_LABELS = {
  num_epochs: "训练轮数",
  learning_rate: "学习率",
  batch_size: "batch size",
  grad_accum: "梯度累积",
  lora_rank: "LoRA rank",
  cutoff_len: "截断长度",
  max_samples: "最多样本数",
  name: "任务名称",
  base_model: "基座模型",
  dataset: "数据集",
  template: "对话模板",
  finetuning_type: "微调方式",
  message: "提问内容",
  max_tokens: "生成长度",
  temperature: "创意度",
  role: "角色",
  content: "内容",
  messages: "对话内容",
  file: "文件",
  tail: "日志行数",
};

function describeValidation(item) {
  const field = Array.isArray(item.loc) ? item.loc[item.loc.length - 1] : "";
  const label = FIELD_LABELS[field] || field || "参数";
  const ctx = item.ctx || {};
  if (item.type === "greater_than") return `${label}要大于 ${ctx.gt}`;
  if (item.type === "greater_than_equal") return `${label}不能小于 ${ctx.ge}`;
  if (item.type === "less_than_equal") return `${label}不能大于 ${ctx.le}`;
  if (item.type === "string_too_short") return `${label}不能为空`;
  if (item.type === "literal_error") return `${label}取值不在允许范围内`;
  if (item.type === "missing") return `缺少${label}`;
  return `${label}${item.msg || "取值不合法"}`;
}

function errorText(data, status) {
  const detail = (data && (data.detail || data.message)) || "";
  if (Array.isArray(detail)) {
    const parts = detail.map(describeValidation);
    return parts.length ? parts.join("；") : `请求参数不对（${status}）`;
  }
  if (typeof detail === "string" && detail) return detail;
  return `请求失败（${status}）`;
}

async function request(path, { method = "GET", body, auth = true } = {}) {
  // FormData 由浏览器自己带 boundary，手动设置 Content-Type 反而会坏掉
  const isForm = body instanceof FormData;
  const headers = {};
  if (!isForm) headers["Content-Type"] = "application/json";
  if (auth && Auth.token) headers.Authorization = `Bearer ${Auth.token}`;

  const resp = await fetch(path, {
    method,
    headers,
    body: body === undefined ? undefined : isForm ? body : JSON.stringify(body),
  });

  if (resp.status === 401 && auth) {
    Auth.clear();
    window.location.href = "/login";
    throw new Error("未登录");
  }

  const text = await resp.text();
  const data = text ? JSON.parse(text) : null;
  if (!resp.ok) {
    throw new Error(errorText(data, resp.status));
  }
  return data;
}

const api = {
  /* 认证 */
  login: (username, password) =>
    request("/api/auth/login", { method: "POST", body: { username, password }, auth: false }),
  me: () => request("/api/auth/me"),
  logout: () => request("/api/auth/logout", { method: "POST" }),

  /* 用户管理 */
  listUsers: (params = {}) => request(`/api/users?${new URLSearchParams(params)}`),
  userOptions: (params = {}) => request(`/api/users/options?${new URLSearchParams(params)}`),
  createUser: (body) => request("/api/users", { method: "POST", body }),
  updateUser: (id, body) => request(`/api/users/${id}`, { method: "PATCH", body }),
  deleteUser: (id) => request(`/api/users/${id}`, { method: "DELETE" }),

  /* 系统监控 */
  overview: () => request("/api/system/overview"),
  history: (points = 30) => request(`/api/system/history?points=${points}`),

  /* 资源分配 */
  resources: () => request("/api/resources"),
  availableResources: () => request("/api/resources/available"),
  userResources: (userId) =>
    request(`/api/resources/user${userId ? `?user_id=${userId}` : ""}`),
  assignResource: (body) => request("/api/resources/assign", { method: "POST", body }),
  allocations: () => request("/api/resources/allocations"),

  /* 课程平台 */
  courses: (params = {}) => request(`/api/courses?${new URLSearchParams(params)}`, { auth: false }),
  courseFilters: () => request("/api/courses/filters", { auth: false }),
  course: (id) => request(`/api/courses/${id}`, { auth: false }),

  /* 竞赛平台 */
  competitions: () => request("/api/competitions"),
  competitionStats: () => request("/api/competitions/stats"),
  teams: (competitionId) => request(`/api/competitions/${competitionId}/teams`),
  createTeam: (competitionId, body) =>
    request(`/api/competitions/${competitionId}/teams`, { method: "POST", body }),
  reviewTeam: (teamId, approve, reason = "") =>
    request(`/api/teams/${teamId}/review`, { method: "POST", body: { approve, reason } }),
  addMember: (teamId, userId) =>
    request(`/api/teams/${teamId}/members`, { method: "POST", body: { user_id: userId } }),
  removeMember: (teamId, userId) =>
    request(`/api/teams/${teamId}/members/${userId}`, { method: "DELETE" }),
  submitWork: (teamId, body) =>
    request(`/api/teams/${teamId}/submissions`, { method: "POST", body }),
  submissions: (teamId) => request(`/api/teams/${teamId}/submissions`),

  /* 大模型应用 */
  chatModels: () => request("/api/chat/models"),
  chatSend: (body) => request("/api/chat", { method: "POST", body }),
  chatSessions: () => request("/api/chat/sessions"),
  chatCreateSession: (body) => request("/api/chat/sessions", { method: "POST", body }),
  chatDeleteSession: (id) => request(`/api/chat/sessions/${id}`, { method: "DELETE" }),
  chatMessages: (id) => request(`/api/chat/sessions/${id}/messages`),
  chatFeedback: (logId, value) =>
    request(`/api/chat/${logId}/feedback`, { method: "POST", body: { value } }),
  chatLogs: (limit = 20) => request(`/api/chat/logs?limit=${limit}`),
  chatAvailableModels: () => request("/api/chat/models/available"),

  /* 文件存储（OSS） */
  fileStatus: () => request("/api/files/status"),
  uploadFile: (file) => {
    const form = new FormData();
    form.append("file", file);
    return request("/api/files/upload", { method: "POST", body: form });
  },

  /* 语音：ASR / TTS */
  voiceStatus: () => request("/api/voice/status"),
  voiceList: () => request("/api/voice/voices"),
  transcribe: (file, durationMs = 0) => {
    const form = new FormData();
    form.append("file", file);
    return request(`/api/voice/transcribe?duration_ms=${Math.round(durationMs)}`, {
      method: "POST",
      body: form,
    });
  },
  voiceTask: (id) => request(`/api/voice/tasks/${id}`),
  voiceTasks: (limit = 20) => request(`/api/voice/tasks?limit=${limit}`),
  tts: (body) => request("/api/voice/tts", { method: "POST", body }),

  /* 视觉 / 全模态 */
  mediaStatus: () => request("/api/multimodal/status"),
  vision: (body) => request("/api/multimodal/vision", { method: "POST", body }),
  omni: (body) => request("/api/multimodal/omni", { method: "POST", body }),

  /* 大模型开发平台（LLaMA Factory） */
  devOverview: () => request("/api/dev/overview"),
  devDatasets: () => request("/api/dev/datasets"),
  devUploadDataset: (file, name) => {
    const form = new FormData();
    form.append("file", file);
    form.append("name", name || "");
    return request("/api/dev/datasets", { method: "POST", body: form });
  },
  devModels: () => request("/api/dev/models"),
  devJobs: (params = {}) => request(`/api/dev/jobs?${new URLSearchParams(params)}`),
  devJob: (id) => request(`/api/dev/jobs/${id}`),
  devJobLog: (id, tail = 200) => request(`/api/dev/jobs/${id}/log?tail=${tail}`),
  createTrainJob: (body) => request("/api/dev/jobs", { method: "POST", body }),
  stopTrainJob: (id) => request(`/api/dev/jobs/${id}/stop`, { method: "POST" }),
  deleteTrainJob: (id) => request(`/api/dev/jobs/${id}`, { method: "DELETE" }),
  devServe: () => request("/api/dev/serve"),
  startServe: (id) => request(`/api/dev/serve/${id}`, { method: "POST" }),
  stopServe: () => request("/api/dev/serve/stop", { method: "POST" }),
  devServeLog: (tail = 120) => request(`/api/dev/serve/log?tail=${tail}`),
  devChat: (body) => request("/api/dev/chat", { method: "POST", body }),
  /* 教学智能体 */
  teachOfferings: () => request("/api/teach/offerings"),
  teachExams: (offeringId) => request(`/api/teach/exams?offering_id=${offeringId}`),
  teachPacks: () => request("/api/teach/packs"),
  teachPack: (id) => request(`/api/teach/packs/${id}`),
  teachCreatePack: (body) => request("/api/teach/packs", { method: "POST", body }),
  teachUpdateQuestion: (id, body) => request(`/api/teach/questions/${id}`, { method: "PATCH", body }),
  teachDeleteQuestion: (id) => request(`/api/teach/questions/${id}`, { method: "DELETE" }),
  teachToBank: (id) => request(`/api/teach/questions/${id}/to-bank`, { method: "POST", body: {} }),
  teachPublish: (id, classIds) => request(`/api/teach/packs/${id}/publish`, { method: "POST", body: { class_ids: classIds } }),
  teachRepublish: (id, classIds) => request(`/api/teach/packs/${id}/republish`, { method: "POST", body: { class_ids: classIds } }),
  teachPosts: () => request("/api/teach/posts"),
  teachPost: (id) => request(`/api/teach/posts/${id}`),
  teachSubmit: (id, answers) => request(`/api/teach/posts/${id}/submit`, { method: "POST", body: { answers } }),
  teachResult: (id) => request(`/api/teach/posts/${id}/result`),
  teachSubmissions: (publishId) => request(`/api/teach/posts/${publishId}/submissions`),
  teachGrade: (answerId, score, reason) => request(`/api/teach/answers/${answerId}/grade`, { method: "PATCH", body: { score, reason } }),
  /* 在线编程 */
  codeStatus: () => request("/api/code/status"),
  codeProblems: () => request("/api/code/problems"),
  codeRun: (problemId, code, mode = "auto") =>
    request("/api/code/run", { method: "POST", body: { problem_id: problemId, code, mode } }),
};

/* ---------- 通用 UI 工具 ---------- */
function toast(message) {
  let el = document.querySelector(".toast");
  if (!el) {
    el = document.createElement("div");
    el.className = "toast";
    document.body.appendChild(el);
  }
  el.textContent = message;
  el.classList.add("show");
  clearTimeout(el._timer);
  el._timer = setTimeout(() => el.classList.remove("show"), 2200);
}

function escapeHtml(value) {
  return String(value ?? "").replace(/[&<>"']/g, (c) => ({
    "&": "&amp;",
    "<": "&lt;",
    ">": "&gt;",
    '"': "&quot;",
    "'": "&#39;",
  })[c]);
}

function formatDate(value, withTime = true) {
  if (!value) return "-";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return String(value);
  const pad = (n) => String(n).padStart(2, "0");
  const day = `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}`;
  return withTime ? `${day} ${pad(date.getHours())}:${pad(date.getMinutes())}` : day;
}

function openModal(title, bodyHtml, { okText = "确定", onOk, width, hideCancel = false } = {}) {
  const mask = document.createElement("div");
  mask.className = "modal-mask";
  mask.innerHTML = `
    <div class="modal" ${width ? `style="width:${width}px"` : ""}>
      <div class="modal-head">${escapeHtml(title)}</div>
      <div class="modal-body">${bodyHtml}</div>
      <div class="modal-foot">
        ${hideCancel ? "" : '<button class="btn" data-close>取消</button>'}
        <button class="btn btn-primary" data-ok>${escapeHtml(okText)}</button>
      </div>
    </div>`;
  document.body.appendChild(mask);

  const close = () => mask.remove();
  const cancelBtn = mask.querySelector("[data-close]");
  if (cancelBtn) cancelBtn.onclick = close;
  mask.addEventListener("click", (event) => {
    if (event.target === mask) close();
  });
  mask.querySelector("[data-ok]").onclick = async () => {
    try {
      const keep = await onOk?.(mask);
      if (keep !== false) close();
    } catch (error) {
      toast(error.message);
    }
  };
  return { mask, close };
}
