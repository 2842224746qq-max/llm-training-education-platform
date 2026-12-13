/* 手写 SVG 折线图：CPU / GPU 使用率曲线 */
(function () {
  const W = 820;
  const H = 300;
  const PAD = { left: 58, right: 30, top: 52, bottom: 54 };

  const plotW = W - PAD.left - PAD.right;
  const plotH = H - PAD.top - PAD.bottom;

  const xOf = (index, count) =>
    count <= 1 ? PAD.left : PAD.left + (plotW * index) / (count - 1);
  const yOf = (value) => PAD.top + plotH * (1 - Math.max(0, Math.min(100, value)) / 100);

  function lineChart({ title, labels = [], series = [], yTicks = [0, 20, 40, 60, 80, 100] }) {
    const count = labels.length;

    const grid = yTicks
      .map((tick) => {
        const y = yOf(tick);
        return `
          <line x1="${PAD.left}" y1="${y}" x2="${W - PAD.right}" y2="${y}" stroke="#eef0f3" stroke-width="1" />
          <text class="chart-axis-text" x="${PAD.left - 12}" y="${y + 4}" text-anchor="end">${tick}%</text>`;
      })
      .join("");

    // 只显示首 / 中 / 尾三个时间标签，避免拥挤
    const labelIndexes = count <= 2 ? labels.map((_, i) => i) : [0, Math.floor((count - 1) / 2), count - 1];
    const xLabels = labelIndexes
      .map((i) => {
        const x = xOf(i, count);
        return `<text class="chart-axis-text" x="${x}" y="${PAD.top + plotH + 22}"
          text-anchor="middle" transform="rotate(-45 ${x} ${PAD.top + plotH + 22})">${escapeHtml(
          labels[i] ?? ""
        )}</text>`;
      })
      .join("");

    const lines = series
      .map((s) => {
        const points = s.data.map((v, i) => `${xOf(i, count)},${yOf(v)}`).join(" ");
        const dots = s.data
          .map((v, i) => `<circle cx="${xOf(i, count)}" cy="${yOf(v)}" r="2.6" fill="${s.color}" />`)
          .join("");
        return `
          <polyline points="${points}" fill="none" stroke="${s.color}" stroke-width="1.8"
            stroke-linejoin="round" stroke-linecap="round" />
          ${dots}`;
      })
      .join("");

    const legend = series
      .map((s, index) => {
        const lx = W - PAD.right - 130;
        const ly = PAD.top - 30 + index * 18;
        return `
          <rect x="${lx}" y="${ly - 8}" width="10" height="10" fill="${s.color}" rx="1" />
          <text class="chart-legend-text" x="${lx + 16}" y="${ly + 1}">${escapeHtml(s.name)}</text>`;
      })
      .join("");

    return `
      <svg class="chart-svg" viewBox="0 0 ${W} ${H}" preserveAspectRatio="xMidYMid meet" role="img">
        <text class="chart-title" x="${PAD.left + plotW / 2}" y="${PAD.top - 22}" text-anchor="middle">${escapeHtml(
      title
    )}</text>
        ${grid}
        ${legend}
        ${lines}
        ${xLabels}
        <line x1="${PAD.left}" y1="${PAD.top}" x2="${PAD.left}" y2="${PAD.top + plotH}" stroke="#f0f2f5" />
        <line x1="${PAD.left}" y1="${PAD.top + plotH}" x2="${W - PAD.right}" y2="${PAD.top + plotH}" stroke="#f0f2f5" />
      </svg>`;
  }

  window.lineChart = lineChart;
})();
