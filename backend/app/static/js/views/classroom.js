/* 视图：课堂平台（学历 / 课程方向筛选 + 课程卡片） */
(function () {
  const I = window.ICONS;
  const state = { level: "全部", category: "全部", q: "" };

  function courseCard(course) {
    return `
      <article class="course-card" data-id="${course.id}">
        <div class="course-badges">
          <span class="badge" style="color:${course.level_color}">${escapeHtml(course.level)}</span>
          <span class="badge" style="color:${course.badge_color}">${escapeHtml(course.category)}</span>
        </div>
        <h3 class="course-title">${escapeHtml(course.title)}</h3>
        <p class="course-desc">${escapeHtml(course.description)}</p>
        <div class="course-foot">
          <span class="meta">${I.book}${course.chapters} 章节</span>
          <span class="meta">${I.clock}${course.hours}小时</span>
        </div>
      </article>`;
  }

  async function showDetail(course) {
    const full = await api.course(course.id);
    openModal(
      "课程详情",
      `
        <div class="detail-head">
          <div>
            <h3 class="detail-title">${escapeHtml(full.title)}</h3>
            <div class="detail-meta">
              <span>${escapeHtml(full.level)}</span>
              <span>${escapeHtml(full.category)}</span>
              <span>${full.chapters} 章节</span>
              <span>${full.hours} 小时</span>
            </div>
          </div>
        </div>
        <p class="entry-desc" style="margin-bottom:14px">${escapeHtml(full.description)}</p>
        <ul class="chapter-list">
          ${full.chapter_list.map((c) => `<li>${escapeHtml(c)}</li>`).join("")}
        </ul>`,
      { okText: "关闭", onOk: () => true, width: 560, hideCancel: true }
    );
  }

  window.VIEWS.classroom = {
    async render(root) {
      const filters = await api.courseFilters();

      root.innerHTML = `
        <div class="card filters">
          <div class="filter-row">
            <span class="filter-label">学历:</span>
            <div class="chip-group" data-group="level">
              ${filters.levels
                .map(
                  (v) =>
                    `<button class="chip ${v === state.level ? "active" : ""}" data-value="${escapeHtml(
                      v
                    )}">${escapeHtml(v)}</button>`
                )
                .join("")}
            </div>
          </div>
          <div class="filter-row" style="margin-bottom:16px">
            <span class="filter-label">课程:</span>
            <div class="chip-group" data-group="category">
              ${filters.categories
                .map(
                  (v) =>
                    `<button class="chip ${v === state.category ? "active" : ""}" data-value="${escapeHtml(
                      v
                    )}">${escapeHtml(v)}</button>`
                )
                .join("")}
            </div>
          </div>
          <div class="search-box">
            <input id="course-search" placeholder="搜索课程名称" value="${escapeHtml(state.q)}" />
            <span class="icon">${I.search}</span>
          </div>
        </div>
        <div class="course-grid" id="course-grid"></div>`;

      const grid = root.querySelector("#course-grid");
      const search = root.querySelector("#course-search");

      async function load() {
        grid.innerHTML = '<div class="empty-state" style="grid-column:1/-1">加载中…</div>';
        const params = {};
        if (state.level !== "全部") params.level = state.level;
        if (state.category !== "全部") params.category = state.category;
        if (state.q.trim()) params.q = state.q.trim();

        const data = await api.courses(params);
        grid.innerHTML = data.items.length
          ? data.items.map(courseCard).join("")
          : `<div class="empty-state" style="grid-column:1/-1">没有匹配的课程，试试调整筛选条件</div>`;

        grid.querySelectorAll(".course-card").forEach((el) => {
          el.onclick = () => {
            const course = data.items.find((c) => String(c.id) === el.dataset.id);
            if (course) showDetail(course).catch((e) => toast(e.message));
          };
        });
      }

      root.querySelectorAll(".chip-group").forEach((group) => {
        group.addEventListener("click", (event) => {
          const chip = event.target.closest(".chip");
          if (!chip) return;
          state[group.dataset.group] = chip.dataset.value;
          group.querySelectorAll(".chip").forEach((c) => c.classList.toggle("active", c === chip));
          load().catch((e) => toast(e.message));
        });
      });

      let timer = null;
      search.addEventListener("input", () => {
        clearTimeout(timer);
        timer = setTimeout(() => {
          state.q = search.value;
          load().catch((e) => toast(e.message));
        }, 250);
      });
      search.addEventListener("keydown", (event) => {
        if (event.key === "Enter") {
          state.q = search.value;
          load().catch((e) => toast(e.message));
        }
      });

      window.onCleanup(() => clearTimeout(timer));
      await load();
    },
  };
})();
