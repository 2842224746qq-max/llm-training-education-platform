/* 视图：教学智能体（教师工作台 / 学生社区）与在线编程
 *
 * 教师：选班课 → 说一句话 → 生成复习包 → 改题/删题补题/入库 → 发布 → 复核改分
 * 学生：社区帖子 → 作答 → 整份提交 → 看答案解析与分数
 * 代码：题目 + 编辑器 → 提交到 Docker 沙箱运行 → 输出与判定
 */
(function () {
  const I = window.ICONS;
  window.VIEWS = window.VIEWS || {};

  const KIND_LABEL = { single: "单选", multiple: "多选", judge: "判断", short: "简答" };
  const isTeacher = () => ["admin", "teacher"].includes((window.AppState?.user || {}).role);
  const esc = (s) => escapeHtml(s == null ? "" : String(s));

  /* ===================== 教学智能体 ===================== */
  const T = {
    tab: "pack",
    offerings: [],
    offeringId: 0,
    exams: [],
    examId: 0,
    packs: [],
    pack: null,
    posts: [],
    post: null,
    answers: {},
    submissions: [],
    result: null,
    instruction: "这个班要进行期末考试了，出 3 道单选、2 道判断、1 道简答",
    spec: { single: 3, judge: 2, short: 1 },
    busy: false,
  };

  function optionList(items, value, label) {
    return items.map((i) => `<option value="${i[value]}" ${i[value] === T.offeringId ? "selected" : ""}>${esc(i[label])}</option>`).join("");
  }

  async function loadOfferings() {
    T.offerings = await api.teachOfferings();
    if (!T.offerings.length) return;
    if (!T.offeringId) T.offeringId = T.offerings[0].offering_id;
    const current = T.offerings.find((o) => o.offering_id === T.offeringId) || T.offerings[0];
    T.offeringId = current.offering_id;
    T.exams = isTeacher() ? await api.teachExams(T.offeringId).catch(() => []) : [];
    T.examId = T.exams.length ? T.exams[0].id : 0;
  }

  function teacherPackPane() {
    const offering = T.offerings.find((o) => o.offering_id === T.offeringId) || {};
    const pack = T.pack;
    return `
      <div class="card mb-18">
        <div class="card-head"><span class="icon">${I.book}</span><h3>① 选范围 · 说需求</h3></div>
        <div class="card-body">
          <div class="form-grid" style="grid-template-columns:1fr 1fr 2fr">
            <div class="form-row"><label>班级 / 课程</label>
              <select id="tOff">${optionList(T.offerings, "offering_id", "class_name")}</select>
            </div>
            <div class="form-row"><label>对应考试</label>
              <select id="tExam">${T.exams.map((e) => `<option value="${e.id}">${esc(e.title)}（${esc(String(e.exam_at).slice(5, 16))}）</option>`).join("") || '<option value="0">（暂未安排考试）</option>'}</select>
            </div>
            <div class="form-row"><label>指令（自然语言，题量会从话里解析）</label>
              <input id="tIns" value="${esc(T.instruction)}" />
            </div>
          </div>
          <div class="row-between">
            <span class="muted" style="font-size:13px">范围：${esc((T.exams[0] || {}).scope || "未填写")} · 地点：${esc((T.exams[0] || {}).place || "未填写")}</span>
            <button class="btn btn-primary" id="tGen">生成复习包</button>
          </div>
        </div>
      </div>

      ${pack ? `
      <div class="card mb-18">
        <div class="card-head"><span class="icon">${I.monitor}</span><h3>② 打磨题目（${pack.questions.length} 道 · v${pack.version} · ${pack.status === "published" ? "已发布" : "草稿"}）</h3>
          <div class="row-gap">
            <button class="btn btn-sm" id="tRepublish">编辑后重新发布</button>
            <button class="btn btn-primary btn-sm" id="tPublish">发布到班级社区</button>
          </div>
        </div>
        <div class="card-body" style="padding-top:8px">
          <p class="entry-desc" style="white-space:pre-wrap;margin:0 0 12px">${esc(pack.notice)}</p>
          ${pack.questions.map((q) => `
            <div class="card" style="margin-bottom:10px;box-shadow:none">
              <div class="card-body" style="padding:12px 14px">
                <div class="row-between">
                  <span><span class="badge badge-soft">${KIND_LABEL[q.kind] || q.kind}</span> ${esc(q.stem)}</span>
                  <span class="row-gap" style="gap:8px">
                    <button class="btn-link" data-edit="${q.id}">编辑</button>
                    <button class="btn-link" data-bank="${q.id}">入库</button>
                    <button class="btn-link danger" data-delq="${q.id}">删除</button>
                  </span>
                </div>
                ${q.options.length ? `<div class="muted" style="font-size:13px;margin-top:6px">${q.options.map((o) => esc(o)).join(" · ")}</div>` : ""}
                <div class="muted" style="font-size:13px;margin-top:4px">答案：${esc(q.answer)}　解析：${esc(q.explanation || "-")}</div>
              </div>
            </div>`).join("")}
        </div>
      </div>

      <div class="card">
        <div class="card-head"><span class="icon">${I.user}</span><h3>③ 复核学生作答</h3></div>
        <div class="card-body" style="padding-top:8px">
          ${(pack.publishes || []).map((p) => `
            <div class="row-between" style="margin-bottom:8px">
              <span class="muted">帖子 #${p.id} · v${p.version}</span>
              <button class="btn btn-sm" data-subs="${p.id}">看提交</button>
            </div>`).join("") || '<p class="entry-desc">发布后才能看到学生提交。</p>'}
          ${T.submissions.map((s) => `
            <div style="border-top:1px solid var(--border);padding:10px 0">
              <div class="row-between"><b>${esc(s.student)}</b><span class="muted">${s.score}/${s.max_score} 分${s.pending ? ` · ${s.pending} 题待评` : ""}</span></div>
              ${s.answers.map((a) => `
                <div class="muted" style="font-size:13px;margin-top:4px">
                  题#${a.question_id}：${esc(a.answer).slice(0, 60)} → ${a.score}/${a.max_score}
                  <input data-grade="${a.id}" placeholder="改分" style="width:70px;margin:0 6px" />
                  <button class="btn-link" data-gradebtn="${a.id}">提交改分</button>
                </div>`).join("")}
            </div>`).join("")}
        </div>
      </div>` : ""}`;
  }

  function studentPane() {
    if (T.post) {
      const post = T.post;
      return `
        <div class="card mb-18">
          <div class="card-head"><span class="icon">${I.book}</span><h3>${esc(post.title)}</h3>
            <span class="badge badge-soft">v${post.version} · ${post.answer_unlocked ? "已提交" : "未提交"}</span>
          </div>
          <div class="card-body">
            <p style="white-space:pre-wrap">${esc(post.body)}</p>
            ${(post.materials || []).map((m) => `<div class="muted" style="font-size:13px">· ${esc(m.title)}：${esc(m.content)}</div>`).join("")}
            <div style="margin-top:12px">
              ${post.questions.map((q, i) => `
                <div class="card" style="margin-bottom:10px;box-shadow:none">
                  <div class="card-body" style="padding:12px 14px">
                    <div><span class="badge badge-soft">${KIND_LABEL[q.kind] || q.kind}</span> ${i + 1}. ${esc(q.stem)}（${q.score} 分）</div>
                    ${q.options.length ? `<div class="muted" style="margin-top:6px">${q.options.map((o) => esc(o)).join("　")}</div>` : ""}
                    <input data-ans="${q.id}" placeholder="${q.kind === "short" ? "写要点" : "填答案，如 A / 对"}"
                      value="${esc(T.answers[q.id] !== undefined ? T.answers[q.id] : ((post.answers[q.id] || {}).answer || ""))}" style="margin-top:8px;width:100%;height:34px;border:1px solid var(--border-strong);border-radius:4px;padding:0 10px" />
                    ${post.answer_unlocked ? `<div class="muted" style="font-size:13px;margin-top:6px">答案：${esc(q.answer)}　解析：${esc(q.explanation || "-")}</div>` : ""}
                  </div>
                </div>`).join("")}
            </div>
            <div class="row-between">
              <span class="muted">${post.answer_unlocked ? `得分 ${post.my_score}/${post.max_score}` : "全部作答后提交，提交后才能看答案解析"}</span>
              <div class="row-gap">
                <button class="btn" id="tBack">返回社区</button>
                <button class="btn btn-primary" id="tSubmit">整份提交</button>
              </div>
            </div>
          </div>
        </div>`;
    }
    return `
      <div class="card">
        <div class="card-head"><span class="icon">${I.book}</span><h3>课程社区（本班复习包）</h3></div>
        <div class="card-body" style="padding-top:8px">
          ${T.posts.length ? T.posts.map((p) => `
            <div class="row-between" style="border-bottom:1px solid var(--border);padding:10px 0">
              <div><b>${esc(p.title)}</b><div class="muted" style="font-size:13px">${esc(p.class_name)} · v${p.version} · ${esc(String(p.published_at).slice(0, 16))}</div></div>
              <span class="row-gap">
                <span class="badge badge-soft">${p.my_status === "submitted" ? `已提交 ${p.my_score ?? ""}` : "待作答"}</span>
                <button class="btn btn-sm" data-open="${p.id}">打开</button>
              </span>
            </div>`).join("") : '<p class="entry-desc">还没有复习包。等老师发布后会出现在这里。</p>'}
        </div>
      </div>`;
  }

  function renderTeach(root) {
    const teacher = isTeacher();
    root.innerHTML = `
      <h2 class="section-title">教学智能体</h2>
      <p class="entry-desc" style="margin:-6px 0 14px">
        ${teacher ? "选班课 → 说需求 → 生成并打磨复习包 → 发布到班级社区 → 复核改分。题目只由你确认后才发给学生。" : "本班老师发布的复习包会出现在这里；全部题目作答后整份提交，才能看到答案解析与分数。"}
      </p>
      <div id="teachPane">${teacher ? teacherPackPane() : studentPane()}</div>`;
    bindTeach(root);
  }

  /* 局部刷新：只重建 #teachPane，避免整页重渲染把输入框和滚动位置冲掉 */
  function refreshPane(root) {
    const pane = root.querySelector("#teachPane");
    if (!pane) return renderTeach(root);
    const active = document.activeElement;
    const focusId = active && active.id ? active.id : (active && active.dataset ? Object.keys(active.dataset)[0] : "");
    const focusKey = active && active.dataset ? (active.dataset.ans || active.dataset.grade || "") : "";
    const caret = active && active.selectionStart != null ? active.selectionStart : null;

    pane.innerHTML = isTeacher() ? teacherPackPane() : studentPane();
    bindTeach(root);

    if (active) {
      let next = focusId ? document.getElementById(focusId) : null;
      if (!next && focusKey && active.dataset.ans) {
        next = root.querySelector(`[data-ans="${active.dataset.ans}"]`);
      }
      if (!next && focusKey && active.dataset.grade) {
        next = root.querySelector(`[data-grade="${active.dataset.grade}"]`);
      }
      if (next && next.focus) {
        next.focus();
        if (caret != null && next.setSelectionRange) {
          try { next.setSelectionRange(caret, caret); } catch (e) { /* 非文本输入忽略 */ }
        }
      }
    }
  }

  function bindTeach(root) {
    const bindInput = (sel, fn) => { const el = root.querySelector(sel); if (el) el.onchange = fn; else return; };
    bindInput("#tOff", async () => {
      T.offeringId = Number(root.querySelector("#tOff").value);
      T.pack = null; T.submissions = [];
      await loadOfferings();
      renderTeach(root);
    });
    bindInput("#tExam", (e) => { T.examId = Number(e.target.value); });
    const insEl = root.querySelector("#tIns");
    if (insEl) insEl.oninput = () => { T.instruction = insEl.value; };

    const gen = root.querySelector("#tGen");
    if (gen) gen.onclick = async () => {
      gen.disabled = true; gen.textContent = "生成中…";
      try {
        const created = await api.teachCreatePack({
          offering_id: T.offeringId, exam_id: T.examId || null, instruction: T.instruction,
        });
        toast(`已生成 ${created.count} 道题：${created.message}`);
        T.pack = await api.teachPack(created.pack_id);
        refreshPane(root);
      } catch (err) { toast(err.message); gen.disabled = false; gen.textContent = "生成复习包"; }
    };

    root.querySelectorAll("[data-edit]").forEach((el) => {
      el.onclick = () => {
        const q = T.pack.questions.find((x) => x.id === Number(el.dataset.edit));
        const html = `
          <div class="form-row"><label>题干</label><textarea id="eqStem">${esc(q.stem)}</textarea></div>
          <div class="form-row"><label>答案</label><input id="eqAns" value="${esc(q.answer)}" /></div>
          <div class="form-row"><label>解析</label><textarea id="eqExp">${esc(q.explanation)}</textarea></div>
          <div class="form-row"><label>分值</label><input id="eqScore" type="number" value="${q.score}" /></div>`;
        openModal("编辑题目", html, {
          onOk: async (mask) => {
            await api.teachUpdateQuestion(q.id, {
              stem: mask.querySelector("#eqStem").value,
              answer: mask.querySelector("#eqAns").value,
              explanation: mask.querySelector("#eqExp").value,
              score: Number(mask.querySelector("#eqScore").value),
            });
            T.pack = await api.teachPack(T.pack.id);
            toast("已保存（改动会在重新发布时只重置这道题）");
            refreshPane(root);
          },
        });
      };
    });
    root.querySelectorAll("[data-delq]").forEach((el) => {
      el.onclick = async () => {
        try {
          const res = await api.teachDeleteQuestion(Number(el.dataset.delq));
          toast(`已删除，补了 ${res.added.length} 道（缺额 ${JSON.stringify(res.deficit)}）`);
          T.pack = await api.teachPack(T.pack.id);
          refreshPane(root);
        } catch (err) { toast(err.message); }
      };
    });
    root.querySelectorAll("[data-bank]").forEach((el) => {
      el.onclick = async () => {
        try { await api.teachToBank(Number(el.dataset.bank)); toast("已存入课程优质题库"); }
        catch (err) { toast(err.message); }
      };
    });
    const pub = root.querySelector("#tPublish");
    if (pub) pub.onclick = async () => {
      try {
        const res = await api.teachPublish(T.pack.id, [T.offerings.find((o) => o.offering_id === T.offeringId).class_id]);
        toast(`已发布（帖子 #${res.published.join(",")}）`);
        T.pack = await api.teachPack(T.pack.id);
        refreshPane(root);
      } catch (err) { toast(err.message); }
    };
    const republish = root.querySelector("#tRepublish");
    if (republish) republish.onclick = async () => {
      try {
        const res = await api.teachRepublish(T.pack.id, []);
        toast(`版本 v${res.version}，改动题 ${res.changed_questions.length} 道，重置作答 ${res.reset_answers} 条`);
        T.pack = await api.teachPack(T.pack.id);
        refreshPane(root);
      } catch (err) { toast(err.message); }
    };
    root.querySelectorAll("[data-subs]").forEach((el) => {
      el.onclick = async () => {
        T.submissions = await api.teachSubmissions(Number(el.dataset.subs));
        refreshPane(root);
      };
    });
    root.querySelectorAll("[data-gradebtn]").forEach((el) => {
      el.onclick = async () => {
        const id = el.dataset.gradebtn;
        const input = root.querySelector(`[data-grade="${id}"]`);
        try {
          const res = await api.teachGrade(Number(id), Number(input.value || 0), "教师复核");
          toast(`已改分为 ${res.score}，提交总分 ${res.submission_score}`);
        } catch (err) { toast(err.message); }
      };
    });

    /* 学生端 */
    root.querySelectorAll("[data-open]").forEach((el) => {
      el.onclick = async () => {
        T.answers = {};
        T.post = await api.teachPost(Number(el.dataset.open));
        refreshPane(root);
      };
    });
    root.querySelectorAll("[data-ans]").forEach((el) => {
      const save = () => { T.answers[Number(el.dataset.ans)] = el.value; };
      el.oninput = save;
      el.onchange = save;
    });
    const back = root.querySelector("#tBack");
    if (back) back.onclick = () => { T.post = null; T.answers = {}; refreshPane(root); };
    const submit = root.querySelector("#tSubmit");
    if (submit) submit.onclick = async () => {
      if (submit.disabled) return;
      submit.disabled = true;
      submit.textContent = "提交中…";
      const payload = T.post.questions.map((q) => {
        const input = root.querySelector(`[data-ans="${q.id}"]`);
        return { question_id: q.id, answer: input ? input.value : (T.answers[q.id] || "") };
      });
      try {
        const res = await api.teachSubmit(T.post.id, payload);
        toast(`已提交：${res.score}/${res.max_score}${res.pending_count ? `，${res.pending_count} 题待评分` : ""}`);
        T.post = await api.teachPost(T.post.id);
        refreshPane(root);
      } catch (err) {
        toast(err.message);
        submit.disabled = false;
        submit.textContent = "整份提交";
      }
    };
  }

  window.VIEWS.teach = {
    async render(root) {
      root.innerHTML = '<div class="card"><div class="card-body">加载中…</div></div>';
      try {
        T.submissions = []; T.pack = null; T.post = null;
        await loadOfferings();
        if (isTeacher()) {
          T.packs = await api.teachPacks();
          if (T.packs.length) T.pack = await api.teachPack(T.packs[0].id);
        } else {
          T.posts = await api.teachPosts();
        }
        renderTeach(root);
      } catch (err) {
        root.innerHTML = `<div class="table-wrap"><div class="table-empty">加载失败：${esc(err.message)}</div></div>`;
      }
    },
  };

  /* ===================== 在线编程 ===================== */
  const C = { problems: [], current: null, status: null, result: null, runs: [], code: null, mode: "auto" };

  function renderCode(root) {
    const p = C.current;
    root.innerHTML = `
      <h2 class="section-title">在线编程</h2>
      <p class="entry-desc" style="margin:-6px 0 14px">
        代码在 Docker 容器里执行（无网络、限 1 核 256MB、超时终止）。
        沙箱状态：<b>${C.status && C.status.ok ? "容器隔离中（" + esc(C.status.docker) + "）" : "不可用"}</b>
      </p>
      <div class="row-between mb-12">
        <span class="muted" style="font-size:13px">执行方式</span>
        <select id="modeSel" style="height:32px">
          <option value="auto" ${C.mode === "auto" ? "selected" : ""}>自动（容器优先，失败重试 1 次后降级本机）</option>
          <option value="docker" ${C.mode === "docker" ? "selected" : ""}>只用容器（失败就报错，由你决定重试或降级）</option>
          <option value="local" ${C.mode === "local" ? "selected" : ""}>只用本机（不占容器，隔离性弱）</option>
        </select>
      </div>
      <div class="grid-2">
        <div class="card">
          <div class="card-head"><span class="icon">${I.book}</span><h3>题目</h3></div>
          <div class="card-body" style="padding-top:8px">
            ${C.problems.map((item) => `
              <div class="row-between" style="border-bottom:1px solid var(--border);padding:8px 0">
                <span>${esc(item.title)} <span class="badge badge-soft">${esc(item.difficulty)}</span></span>
                <button class="btn btn-sm" data-pick="${item.id}">打开</button>
              </div>`).join("")}
          </div>
        </div>
        <div class="card">
          <div class="card-head"><span class="icon">${I.code}</span><h3>${p ? esc(p.title) : "选择一道题"}</h3></div>
          <div class="card-body">
            ${p ? `
              <p class="entry-desc">${esc(p.description)}</p>
              <div class="muted" style="font-size:13px">样例输入：<code>${esc(p.stdin)}</code>　期望输出：<code>${esc(p.expected)}</code></div>
              <textarea id="codeBox" rows="14" style="width:100%;margin-top:10px;font-family:monospace;font-size:13px">${esc(C.code !== null ? C.code : (p.template || ""))}</textarea>
              <div class="row-between" style="margin-top:10px">
                <span style="font-size:13px">
                  ${C.result ? `${C.result.passed ? '<span class="status-tag status-succeeded">通过</span>' : '<span class="status-tag status-failed">未通过</span>'}
                    <span class="status-tag ${C.result.backend === "docker" ? "status-running" : "status-starting"}">${C.result.backend === "docker" ? "容器内执行" : C.result.backend === "local" ? "本机执行" : "未执行"}</span>
                    ${C.result.degraded ? '<span class="status-tag status-starting">已降级</span>' : ""}
                    <span class="muted">${C.result.duration_ms}ms</span>` : ""}
                </span>
                <span class="row-gap" style="gap:8px">
                  ${C.result && C.result.remote_failed ? '<button class="btn btn-sm" id="retryRemote">重试容器</button><button class="btn btn-sm" id="useLocal">改用本机</button>' : ""}
                  <button class="btn btn-primary" id="runBtn">运行</button>
                </span>
              </div>
              ${C.result ? `<pre class="log-box" style="height:220px">${esc(C.result.stdout || "")}${C.result.stderr ? "\n[stderr] " + esc(C.result.stderr) : ""}</pre>` : ""}
            ` : '<p class="entry-desc">从左边选一道题开始。</p>'}
          </div>
        </div>
      </div>`;
    root.querySelectorAll("[data-pick]").forEach((el) => {
      el.onclick = () => {
        C.current = C.problems.find((x) => x.id === Number(el.dataset.pick));
        C.result = null;
        C.code = null; // 换题才回到模板，同一题不覆盖用户写的代码
        renderCode(root);
      };
    });
    const box = root.querySelector("#codeBox");
    if (box) box.oninput = () => { C.code = box.value; };
    const modeSel = root.querySelector("#modeSel");
    if (modeSel) modeSel.onchange = () => { C.mode = modeSel.value; toast(`执行方式：${modeSel.selectedOptions[0].textContent.slice(0, 12)}…`); };
    const doRun = async (overrideMode) => {
      const mode = overrideMode || C.mode;
      const btn = root.querySelector("#runBtn");
      if (btn) { btn.disabled = true; btn.textContent = "运行中…"; }
      try {
        C.result = await api.codeRun(C.current.id, (box && box.value) || C.code || "", mode);
      } catch (err) {
        toast(err.message);
      }
      renderCode(root);
    };
    ["#retryRemote", "#useLocal"].forEach((sel) => {
      const el = root.querySelector(sel);
      if (el) el.onclick = () => doRun(sel === "#retryRemote" ? "docker" : "local");
    });
    const run = root.querySelector("#runBtn");
    if (run) run.onclick = () => {
      if (run.disabled) return;
      if (box) C.code = box.value;
      doRun(C.mode);
    };
  }

  window.VIEWS.code = {
    async render(root) {
      root.innerHTML = '<div class="card"><div class="card-body">加载中…</div></div>';
      try {
        [C.status, C.problems] = await Promise.all([api.codeStatus().catch(() => null), api.codeProblems()]);
        if (!C.current && C.problems.length) C.current = C.problems[0];
        renderCode(root);
      } catch (err) {
        root.innerHTML = `<div class="table-wrap"><div class="table-empty">加载失败：${esc(err.message)}</div></div>`;
      }
    },
  };
})();
