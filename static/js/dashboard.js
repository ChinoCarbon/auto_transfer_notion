document.addEventListener("DOMContentLoaded", () => {
  let allAlerts = [];
  let mutedCoins = new Set();
  let chart;
  let currentSort = { key: 'count', asc: false };

  const CHAIN_MAP = { "1": "ETH", "56": "BSC", "ETH": "ETH", "BSC": "BSC", "SOL": "SOL" };

  function normalizeChain(val) {
    return CHAIN_MAP[String(val)] || String(val);
  }

  async function fetchAlerts() {
    try {
      const res = await fetch('/alerts');
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      allAlerts = await res.json();
    } catch (e) {
      console.error('加载警报失败:', e);
      allAlerts = [];
    }
    renderCoinTable();
  }

  function renderCoinTable() {
    const chain = document.getElementById("chainFilter").value;
    const filtered = allAlerts.filter(a => {
      if (chain === "ALL") return true;
      return normalizeChain(a.chain) === chain;
    });

    const summary = {};
    for (const a of filtered) {
      if (mutedCoins.has(a.coin)) continue;
      summary[a.coin] = summary[a.coin] || { chain: normalizeChain(a.chain), count: 0, lastType: a.type, lastEnd: a.end };
      summary[a.coin].count += 1;
      summary[a.coin].lastType = a.type;
      summary[a.coin].lastEnd = a.end;
    }

    const sorted = Object.entries(summary).sort((a, b) => {
      const ai = a[1];
      const bi = b[1];
      if (currentSort.key === 'count') {
        return currentSort.asc ? (ai.count - bi.count) : (bi.count - ai.count);
      }
      if (currentSort.key === 'lastEnd') {
        const at = ai.lastEnd ? new Date(ai.lastEnd).getTime() : 0;
        const bt = bi.lastEnd ? new Date(bi.lastEnd).getTime() : 0;
        return currentSort.asc ? (at - bt) : (bt - at);
      }
      return 0;
    });
    const tbody = document.querySelector("#coinTable tbody");
    if (sorted.length === 0) {
      tbody.innerHTML = `<tr><td colspan="6" style="text-align:center;color:#888;">暂无警报记录（共加载 ${allAlerts.length} 条原始数据）</td></tr>`;
      return;
    }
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
  const thCount = document.getElementById("thCount");
  const thLastEnd = document.getElementById("thLastEnd");
  if (thCount) {
    thCount.style.cursor = 'pointer';
    thCount.title = '点击排序';
    thCount.addEventListener('click', () => {
      if (currentSort.key === 'count') {
        currentSort.asc = !currentSort.asc;
      } else {
        currentSort = { key: 'count', asc: false };
      }
      renderCoinTable();
    });
  }
  if (thLastEnd) {
    thLastEnd.style.cursor = 'pointer';
    thLastEnd.title = '点击排序';
    thLastEnd.addEventListener('click', () => {
      if (currentSort.key === 'lastEnd') {
        currentSort.asc = !currentSort.asc;
      } else {
        currentSort = { key: 'lastEnd', asc: false };
      }
      renderCoinTable();
    });
  }
  fetchAlerts();
  setInterval(fetchAlerts, 5000);
});

// ===================== 币种管理 =====================
async function loadCoins() {
  document.getElementById("coin-manager").style.display = "block";
  document.getElementById("exchange-manager").style.display = "none";
  const res = await fetch("/coins");
  const data = await res.json();
  const tbody = document.querySelector("#coin-table tbody");
  tbody.innerHTML = "";
  data.forEach(c => {
    const row = document.createElement("tr");
    row.innerHTML = `
      <td>${c.coin}</td>
      <td>${c.chain}</td>
      <td>${c.chainid}</td>
      <td>${c.address}</td>
      <td><button onclick="deleteCoin('${c.address}')">删除</button></td>`;
    tbody.appendChild(row);
  });
}

async function addCoin() {
  const coin = document.getElementById("coinName").value.trim();
  const address = document.getElementById("coinAddr").value.trim();
  const chain = document.getElementById("coinChain").value.trim();
  const chainid = parseInt(document.getElementById("coinChainId").value.trim());
  if (!coin || !address) return alert("请填写完整信息");
  const res = await fetch("/coins", {
    method: "POST",
    headers: {"Content-Type": "application/json"},
    body: JSON.stringify({coin, address, chain, chainid})
  });
  const result = await res.json();
  if (result.success) alert("✅ 添加成功"); else alert("❌ 添加失败");
  loadCoins();
}

async function deleteCoin(address) {
  if (!confirm("确认删除该币？")) return;
  const res = await fetch("/coins", {
    method: "DELETE",
    headers: {"Content-Type": "application/json"},
    body: JSON.stringify({address})
  });
  const result = await res.json();
  if (result.success) alert("✅ 删除成功"); else alert("❌ 删除失败");
  loadCoins();
}

async function syncCoinsFromExcel() {
  if (!confirm("从 allcoins.xlsx 同步币表，并自动加入有合约地址的新币？")) return;
  const res = await fetch("/coins/sync", {
    method: "POST",
    headers: {"Content-Type": "application/json"},
    body: JSON.stringify({auto_add: true})
  });
  const result = await res.json();
  if (!result.success) return alert("❌ 同步失败: " + (result.error || "未知错误"));
  alert(`✅ 同步完成\nmerged_coins.xlsx 已更新\n自动加入 ${result.added_count} 个新币\n跳过 ${result.skipped_count} 个`);
  loadCoins();
}

// ===================== 交易所管理 =====================
async function loadExchanges() {
  document.getElementById("exchange-manager").style.display = "block";
  document.getElementById("coin-manager").style.display = "none";
  const res = await fetch("/exchanges");
  const data = await res.json();
  const tbody = document.querySelector("#exchange-table tbody");
  tbody.innerHTML = "";
  data.forEach(ex => {
    const row = document.createElement("tr");
    row.innerHTML = `
      <td>${ex.label}</td>
      <td><code>${ex.address}</code></td>
      <td><button onclick="deleteExchange('${ex.address}')">删除</button></td>`;
    tbody.appendChild(row);
  });
}

async function addExchange() {
  const label = document.getElementById("exLabel").value.trim();
  const address = document.getElementById("exAddr").value.trim();
  if (!label || !address) return alert("请填写完整信息");
  const res = await fetch("/exchanges", {
    method: "POST",
    headers: {"Content-Type": "application/json"},
    body: JSON.stringify({label, address})
  });
  const result = await res.json();
  if (result.success) alert("✅ 添加成功"); else alert("❌ 添加失败");
  loadExchanges();
}

async function deleteExchange(address) {
  if (!confirm("确认删除该交易所？")) return;
  const res = await fetch("/exchanges", {
    method: "DELETE",
    headers: {"Content-Type": "application/json"},
    body: JSON.stringify({address})
  });
  const result = await res.json();
  if (result.success) alert("✅ 删除成功"); else alert("❌ 删除失败");
  loadExchanges();
}
