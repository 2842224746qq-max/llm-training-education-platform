/* 视图：竞赛报名系统（赛事列表、报名组队、队伍管理、资格审核、作品提交） */
(function () {
  const state = { competitions: [], selectedId: null, teams: [], stats: null };
  const STATUS_TEXT = {
    "报名中": "报名中",
    "进行中": "进行中",
    "已结束": "已结束",
    pending_school_review: "待校审",
    active: "已通过",
    rejected: "已驳回",
  };
  const ROLE_TEXT = { admin: "管理员", teacher: "教师", student: "学生" };

  function compCard(comp, user) {
    const selected = state.selectedId === comp.id;
    const canSignup = user.role === "student" && comp.status === "报名中" && !comp.my_team_id;
    return `
      <article class="comp-card ${selected ? "selected" : ""}" data-id="${comp.id}">
        <div class="comp-head">
          <div>
            <h3 class="comp-title">${escapeHtml(comp.title)}</h3>
            <p class="comp-subtitle">${escapeHtml(comp.subtitle || comp.description)}</p>
          </div>
          <span class="status-tag status-${comp.status}">${escapeHtml(STATUS_TEXT[comp.status] || comp.status)}</span>
        </div>
        <div class="comp-meta">
          <div><span class="k">报名时间</span>${formatDate(comp.signup_start, false)} ~ ${formatDate(
      comp.signup_end,
      false
    )}</div>
          <div><span class="k">队伍规模</span>${comp.team_size_min}-${comp.team_size_max} 人</div>
          <div><span class="k">赛道 / 组别</span>${escapeHtml(comp.tracks.join("、") || "-")}</div>
        </div>
        <div class="comp-foot">
          <span class="muted">已报名 ${comp.team_count} 支队伍 · ${escapeHtml(comp.level)}组</span>
          <span class="row-gap">
            <button class="btn btn-sm" data-action="view">查看队伍</button>
            ${
              canSignup
                ? '<button class="btn btn-sm btn-primary" data-action="signup">报名参赛</button>'
                : comp.my_team_id
                  ? '<span class="status-tag status-active">已报名</span>'
                  : ""
            }
          </span>
        </div>
      </article>`;
  }

  function teamRow(team, user) {
    const isCaptain = team.captain.id === user.id;
    const isAdmin = user.role === "admin";
    const members = team.members
      .map(
        (m) => `
        <span class="member-chip">
          <span class="avatar-sm">${escapeHtml((m.name || m.username).slice(0, 1))}</span>
          ${escapeHtml(m.name)}${m.role === "captain" ? "（队长）" : ""}
          ${
            isCaptain && m.role !== "captain"
              ? `<span class="remove" data-remove="${m.id}" title="移除成员">×</span>`
              : ""
          }
        </span>`
      )
      .join("");

    const actions = [];
    if (isAdmin && team.status === "pending_school_review") {
      actions.push(`<button class="btn-link" data-review="approve">通过</button>`);
      actions.push(`<button class="btn-link danger" data-review="reject">驳回</button>`);
    }
    if (isCaptain) {
      actions.push(`<button class="btn-link" data-add>邀请队员</button>`);
      if (team.status === "active") actions.push(`<button class="btn-link" data-submit>提交作品</button>`);
    }
    if (!actions.length) actions.push('<span class="muted">-</span>');

    return `
      <tr data-team="${team.id}">
        <td style="color:#111827;font-weight:500">${escapeHtml(team.name)}</td>
        <td>${escapeHtml(team.school || "-")}</td>
        <td>${escapeHtml(team.captain.name)}</td>
        <td><div class="member-list">${members}</div></td>
        <td>
          <span class="status-tag status-${team.status}">${escapeHtml(
      STATUS_TEXT[team.status] || team.status
    )}</span>
          ${team.review_comment ? `<div class="muted" style="font-size:12px;margin-top:4px">${escapeHtml(team.review_comment)}</div>` : ""}
        </td>
        <td>${actions.join("")}</td>
      </tr>`;
  }

  function teamsPanel(user) {
    const comp = state.competitions.find((c) => c.id === state.selectedId);
    if (!comp) return "";

    const myTeam = state.teams.find((t) => t.members.some((m) => m.id === user.id));
    const hint =
      user.role === "student" && !myTeam && comp.status === "报名中"
        ? `<div class="empty-state">你还没有报名该赛事，点击上方「报名参赛」创建队伍</div>`
        : `<div class="empty-state">${
            user.role === "teacher" ? "暂无你指导的队伍" : "该赛事暂无队伍"
          }</div>`;

    return `
      <div class="card section-gap">
        <div class="card-head">
          <span class="icon">${window.ICONS.user}</span>
          <h3>${escapeHtml(comp.title)} · 队伍列表</h3>
          <span class="muted" style="margin-left:auto;font-size:13px">共 ${state.teams.length} 支</span>
        </div>
        ${
          state.teams.length
            ? `<table class="data-table">
                <thead><tr>
                  <th>队伍名称</th><th>学校</th><th>队长</th><th>成员</th><th>审核状态</th><th>操作</th>
                </tr></thead>
                <tbody>${state.teams.map((t) => teamRow(t, user)).join("")}</tbody>
              </table>`
            : hint
        }
      </div>`;
  }

  async function refresh(root, user) {
    const [comps, stats] = await Promise.all([api.competitions(), api.competitionStats()]);
    state.competitions = comps.items;
    state.stats = stats;
    if (!state.selectedId) state.selectedId = comps.items[0]?.id ?? null;
    if (state.selectedId) {
      const data = await api.teams(state.selectedId);
      state.teams = data.items;
    }
    paint(root, user);
  }

  function paint(root, user) {
    const stats = state.stats;
    root.innerHTML = `
      <div class="stats-strip">
        <div class="stat-card"><div class="label">赛事总数</div><div class="value" style="color:var(--blue)">${
          stats.competitions
        }</div></div>
        <div class="stat-card"><div class="label">报名队伍</div><div class="value" style="color:var(--green)">${
          stats.teams
        }</div></div>
        <div class="stat-card"><div class="label">待校审队伍</div><div class="value" style="color:var(--orange)">${
          stats.pending_review
        }</div></div>
      </div>
      <div class="comp-grid">
        ${state.competitions.map((c) => compCard(c, user)).join("")}
      </div>
      <div id="teams-panel">${teamsPanel(user)}</div>`;

    root.querySelectorAll(".comp-card").forEach((card) => {
      const id = Number(card.dataset.id);
      card.querySelector('[data-action="view"]').onclick = () => select(root, user, id);
      card.querySelector('[data-action="signup"]')?.addEventListener("click", () =>
        signup(root, user, id)
      );
    });

    bindTeamActions(root, user);
  }

  async function select(root, user, id) {
    state.selectedId = id;
    const data = await api.teams(id);
    state.teams = data.items;
    paint(root, user);
  }

  function bindTeamActions(root, user) {
    root.querySelectorAll("[data-team]").forEach((row) => {
      const teamId = Number(row.dataset.team);
      const team = state.teams.find((t) => t.id === teamId);
      if (!team) return;

      row.querySelectorAll("[data-remove]").forEach((el) => {
        el.onclick = async () => {
          try {
            await api.removeMember(teamId, Number(el.dataset.remove));
            toast("已移除该成员");
            await select(root, user, state.selectedId);
          } catch (error) {
            toast(error.message);
          }
        };
      });

      row.querySelector('button[data-review="approve"]')?.addEventListener("click", () =>
        review(root, user, team, true)
      );
      row.querySelector('button[data-review="reject"]')?.addEventListener("click", () =>
        review(root, user, team, false)
      );
      row.querySelector("[data-add]")?.addEventListener("click", () => addMember(root, user, team));
      row.querySelector("[data-submit]")?.addEventListener("click", () => submitWork(root, user, team));
    });
  }

  function review(root, user, team, approve) {
    if (approve) {
      api
        .reviewTeam(team.id, true, "材料齐全，审核通过")
        .then(async () => {
          toast("已通过资格审核");
          await select(root, user, state.selectedId);
        })
        .catch((e) => toast(e.message));
      return;
    }
    openModal(
      "驳回队伍资格",
      `<div class="form-grid">
        <div class="form-row">
          <label>驳回原因</label>
          <textarea id="reject-reason" placeholder="请填写驳回原因，队伍可据此修改后重新提交"></textarea>
        </div>
      </div>`,
      {
        okText: "确认驳回",
        onOk: async (mask) => {
          const reason = mask.querySelector("#reject-reason").value.trim();
          if (!reason) {
            toast("请填写驳回原因");
            return false;
          }
          await api.reviewTeam(team.id, false, reason);
          toast("已驳回该队伍");
          await select(root, user, state.selectedId);
        },
      }
    );
  }

  function signup(root, user, competitionId) {
    const comp = state.competitions.find((c) => c.id === competitionId);
    openModal(
      "报名参赛",
      `<div class="form-grid">
        <div class="form-row">
          <label>队伍名称</label>
          <input id="team-name" placeholder="例如：深蓝一队" />
        </div>
        <div class="form-row">
          <label>所属学校</label>
          <input id="team-school" value="${escapeHtml(user.school || "")}" placeholder="请输入学校名称" />
        </div>
        <div class="form-row">
          <label>赛道</label>
          <select id="team-track">
            ${(comp.tracks.length ? comp.tracks : ["默认赛道"])
              .map((t) => `<option value="${escapeHtml(t)}">${escapeHtml(t)}</option>`)
              .join("")}
          </select>
          <div class="hint">${comp.team_size_min}-${comp.team_size_max} 人组队，提交后进入待校审状态</div>
        </div>
      </div>`,
      {
        okText: "提交报名",
        onOk: async (mask) => {
          const name = mask.querySelector("#team-name").value.trim();
          if (name.length < 2) {
            toast("队伍名称至少 2 个字符");
            return false;
          }
          const created = await api.createTeam(competitionId, {
            name,
            school: mask.querySelector("#team-school").value.trim(),
            track: mask.querySelector("#team-track").value,
          });
          toast("报名成功，等待校审");
          state.selectedId = competitionId;
          await refresh(root, user);
          return true;
        },
      }
    );
  }

  async function addMember(root, user, team) {
    const options = await api.userOptions({ role: "student" });
    const memberIds = new Set(team.members.map((m) => m.id));
    const candidates = options.items.filter((u) => !memberIds.has(u.id));

    openModal(
      "邀请队员",
      candidates.length
        ? `<div class="form-grid">
            <div class="form-row">
              <label>选择学生</label>
              <select id="member-select">
                ${candidates
                  .map(
                    (u) =>
                      `<option value="${u.id}">${escapeHtml(u.name)}（${escapeHtml(u.username)}）· ${escapeHtml(
                        u.school || "未填写学校"
                      )}</option>`
                  )
                  .join("")}
              </select>
              <div class="hint">队伍当前 ${team.members.length} 人</div>
            </div>
          </div>`
        : '<p class="entry-desc">没有可邀请的学生账号。</p>',
      {
        okText: "加入队伍",
        onOk: async (mask) => {
          const selectEl = mask.querySelector("#member-select");
          if (!selectEl) return true;
          await api.addMember(team.id, Number(selectEl.value));
          toast("已添加队员");
          await select(root, user, state.selectedId);
        },
      }
    );
  }

  function submitWork(root, user, team) {
    openModal(
      "提交作品",
      `<div class="form-grid">
        <div class="form-row">
          <label>赛段</label>
          <select id="sub-stage">
            <option value="初赛">初赛</option>
            <option value="决赛">决赛</option>
          </select>
        </div>
        <div class="form-row">
          <label>作品标题</label>
          <input id="sub-title" placeholder="例如：校园问答助手方案书" />
        </div>
        <div class="form-row">
          <label>作品说明 / 链接</label>
          <textarea id="sub-content" placeholder="填写作品简介、Git 仓库地址或 ZIP 文件说明"></textarea>
          <div class="hint">正式提交后队伍名单与材料将按赛事规则冻结</div>
        </div>
      </div>`,
      {
        okText: "提交",
        onOk: async (mask) => {
          const title = mask.querySelector("#sub-title").value.trim();
          const content = mask.querySelector("#sub-content").value.trim();
          if (!title) {
            toast("请填写作品标题");
            return false;
          }
          await api.submitWork(team.id, {
            stage: mask.querySelector("#sub-stage").value,
            title,
            content,
          });
          toast("作品已提交");
          await select(root, user, state.selectedId);
        },
      }
    );
  }

  window.VIEWS.competition = {
    async render(root, _segments, appState) {
      const user = appState.user;
      root.innerHTML = '<div class="empty-state">加载中…</div>';
      await refresh(root, user);
    },
  };
})();
