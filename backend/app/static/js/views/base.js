/* 视图：404 兜底（大模型开发平台已拆到 views/dev.js） */
(function () {
  window.VIEWS = window.VIEWS || {};

  window.VIEWS.notFound = {
    async render(root) {
      root.innerHTML = '<div class="empty-state">页面不存在</div>';
    },
  };
})();
