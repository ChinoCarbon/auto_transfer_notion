document.addEventListener("DOMContentLoaded", () => {
  let allAlerts = [];
  let mutedCoins = new Set();
  let chart;

  async function fetchAlerts() {
    const res = await fetch('/alerts');
    allAlerts = await res.json();
    renderCoinTable();
  }

  function renderCoinTable() {
    const chain = document.getElementById("chainFilter").value;
    const filtered = allAlerts.filter(a => chain === "ALL" || a.chain === chain);

    const summary = {};
    for (const a of filtered) {
      if (mutedCoins.has(a.coin)) continue;
      summary[a.coin] = summary[a.coin] || { chain: a.chain, count: 0, lastType: a.type, lastEnd: a.end };
      summary[a.coin].count += 1;
      summary[a.coin].lastType = a.type;
      summary[a.coin].lastEnd = a.end;
    }

    const sorted = Object.entries(summary).sort((a,b) => b[1].count - a[1].count);
    const tbody = document.querySelector("#coinTable tbody");
    tbody.innerHTML = sorted.map(([coin, info]) => `
      <tr data-coin="${coin}">
        <td>${coin}</td>
        <td>${info.chain}</td>
        <td>${info.count}</td>
        <td>${info.lastType || "无"}</td>
        <td>${info.lastEnd ? info.lastEnd.slice(5,16) : "-"}</td>
        <td>
          <button class="view-btn">查看</button>
          <button class="mute-btn">屏蔽</button>
        </td>
      </tr>`).join('');

    tbody.querySelectorAll(".view-btn").forEach(btn => {
      btn.onclick = e => {
        const coin = e.target.closest("tr").getAttribute("data-coin");
        showDetails(coin);
      };
    });

    tbody.querySelectorAll(".mute-btn").forEach(btn => {
      btn.onclick = e => {
        const coin = e.target.closest("tr").getAttribute("data-coin");
        mutedCoins.add(coin);
        renderCoinTable();
      };
    });
  }

  function showDetails(coin) {
    const data = allAlerts.filter(a => a.coin === coin);
    const expand = document.getElementById("expandArea");
    const title = document.getElementById("expandTitle");
    const tableBody = document.querySelector("#detailTable tbody");
    const chartDiv = document.getElementById("chart");

    title.textContent = `${coin} — 警报详情 (${data.length})`;
    expand.style.display = "block";

    const grouped = {};
    for (const a of data) {
      const t = a.start.slice(0, 16);
      grouped[t] = (grouped[t] || 0) + a.volume;
    }
    const x = Object.keys(grouped);
    const y = Object.values(grouped);
    if (!chart) chart = echarts.init(chartDiv);
    chart.setOption({
      backgroundColor: '#101820',
      textStyle: { color: '#ccc' },
      tooltip: { trigger: 'axis' },
      grid: { left: 50, right: 30, top: 40, bottom: 40 },
      xAxis: { type: 'category', data: x, axisLabel: { color: '#ccc' } },
      yAxis: { type: 'value', axisLabel: { color: '#ccc' } },
      series: [{
        data: y,
        type: 'line',
        smooth: true,
        symbol: 'circle',
        symbolSize: 5,
        lineStyle: { color: '#00baff', width: 3 },
        areaStyle: {
          color: new echarts.graphic.LinearGradient(0, 0, 0, 1, [
            { offset: 0, color: 'rgba(0,136,212,0.4)' },
            { offset: 1, color: 'rgba(0,136,212,0)' }
          ])
        }
      }]
    });

    tableBody.innerHTML = data.slice(-50).reverse().map(a =>
      `<tr><td>${a.type}</td><td>${a.start.slice(5,16)} ~ ${a.end.slice(5,16)}</td><td>${a.volume}</td></tr>`
    ).join('');
  }

  document.getElementById("chainFilter").addEventListener("change", renderCoinTable);
  fetchAlerts();
  setInterval(fetchAlerts, 5000);
});
