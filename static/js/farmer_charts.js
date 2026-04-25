/**
 * farmer_charts.js — AgriDirect Farmer Analytics Charts
 * =======================================================
 * Uses Chart.js v4 (loaded via CDN in the template).
 *
 * Charts rendered:
 *   #revenueChart      Line  — daily revenue + cumulative (dual axis)
 *   #categoryChart     Doughnut — revenue by product category
 *   #topProductsChart  Horizontal bar — top products by revenue
 *   #stockChart        Stacked area — harvest / ordered / spoilage
 *   #orderStatusChart  Doughnut — order funnel breakdown
 *
 * All data fetched from /farmer/api/analytics?days=N
 * Period selector (7d/30d/90d/365d) triggers refetch + chart update.
 */

'use strict';

(function () {

  /* ── Design tokens (match CSS variables) ────────────────────── */
  const COLORS = {
    blue:    '#2563eb',
    blue2:   '#60a5fa',
    green:   '#22c55e',
    amber:   '#f59e0b',
    red:     '#ef4444',
    purple:  '#8b5cf6',
    teal:    '#14b8a6',
    orange:  '#f97316',
    gray:    '#94a3b8',
    muted:   'rgba(148,163,184,0.15)',
  };

  const STATUS_COLORS = {
    Pending:   COLORS.amber,
    Accepted:  COLORS.blue,
    Shipped:   COLORS.teal,
    Delivered: COLORS.green,
    Cancelled: COLORS.red,
    Rejected:  COLORS.gray,
  };

  const CAT_PALETTE = [
    COLORS.blue, COLORS.green, COLORS.amber, COLORS.purple,
    COLORS.teal, COLORS.orange, COLORS.red, COLORS.blue2,
  ];

  /* ── Chart registry ─────────────────────────────────────────── */
  const charts = {};

  /* ── Shared Chart.js defaults ───────────────────────────────── */
  Chart.defaults.font.family = "'DM Sans', system-ui, sans-serif";
  Chart.defaults.font.size   = 12;
  Chart.defaults.color       = '#64748b';
  Chart.defaults.plugins.legend.display = false;

  function tooltipDefaults() {
    return {
      backgroundColor: 'rgba(15,23,42,0.92)',
      titleColor:      '#f8fafc',
      bodyColor:       '#cbd5e1',
      borderColor:     'rgba(255,255,255,0.08)',
      borderWidth:     1,
      padding:         12,
      cornerRadius:    8,
      displayColors:   true,
      boxPadding:      4,
    };
  }

  /* ── Fetch analytics data ───────────────────────────────────── */
  async function fetchAnalytics(days) {
    setLoadingState(true);
    try {
      const res  = await fetch(`/farmer/api/analytics?days=${days}`, { credentials: 'include' });
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const data = await res.json();
      return data;
    } catch (e) {
      showError(`Failed to load analytics: ${e.message}`);
      return null;
    } finally {
      setLoadingState(false);
    }
  }

  /* ── Render all charts from data ────────────────────────────── */
  function renderAll(data) {
    if (!data) return;
    updateKPICards(data.kpis, data.weekly);
    renderRevenueChart(data.revenue_trend);
    renderCategoryChart(data.category_revenue);
    renderTopProductsChart(data.top_products);
    renderStockChart(data.stock_timeline);
    renderOrderStatusChart(data.order_statuses);
    renderLowStockAlerts(data.low_stock);
    updateTimestamp(data.generated_at);
  }

  /* ── KPI cards ──────────────────────────────────────────────── */
  function updateKPICards(kpis, weekly) {
    setText('kpi-revenue',    `$${kpis.total_revenue.toLocaleString('en-US', {minimumFractionDigits:2})}`);
    setText('kpi-orders',     kpis.total_orders);
    setText('kpi-completed',  kpis.completed_orders);
    setText('kpi-avg-order',  `$${kpis.avg_order_value.toFixed(2)}`);
    setText('kpi-items-sold', kpis.total_items_sold.toLocaleString());
    setText('kpi-products',   kpis.active_products);
    setText('kpi-pending',    kpis.pending_orders);

    // Revenue change badge
    const badge = document.getElementById('kpi-revenue-change');
    if (badge && kpis.revenue_change_pct !== undefined) {
      const pct  = kpis.revenue_change_pct;
      const up   = pct >= 0;
      badge.textContent = `${up ? '▲' : '▼'} ${Math.abs(pct)}% vs prev. period`;
      badge.style.color = up ? COLORS.green : COLORS.red;
    }

    // Weekly comparison
    if (weekly) {
      setText('kpi-this-week', `$${weekly.this_week.toFixed(2)}`);
      setText('kpi-last-week', `$${weekly.last_week.toFixed(2)}`);
      const wBadge = document.getElementById('kpi-week-change');
      if (wBadge) {
        const up = weekly.change_pct >= 0;
        wBadge.textContent = `${up ? '▲' : '▼'} ${Math.abs(weekly.change_pct)}%`;
        wBadge.style.color = up ? COLORS.green : COLORS.red;
      }
    }
  }

  /* ── Revenue trend line chart ───────────────────────────────── */
  function renderRevenueChart(data) {
    const ctx = getCtx('revenueChart');
    if (!ctx) return;

    const cfg = {
      type: 'line',
      data: {
        labels:   data.labels,
        datasets: [
          {
            label:           'Daily Revenue',
            data:            data.values,
            borderColor:     COLORS.blue,
            backgroundColor: 'rgba(37,99,235,0.08)',
            borderWidth:     2.5,
            pointRadius:     3,
            pointHoverRadius:6,
            pointBackgroundColor: COLORS.blue,
            fill:            true,
            tension:         0.4,
            yAxisID:         'y',
          },
          {
            label:           'Cumulative',
            data:            data.cumulative,
            borderColor:     COLORS.green,
            backgroundColor: 'transparent',
            borderWidth:     1.5,
            borderDash:      [5, 4],
            pointRadius:     0,
            fill:            false,
            tension:         0.4,
            yAxisID:         'y2',
          },
        ],
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        interaction: { mode: 'index', intersect: false },
        plugins: {
          legend:  { display: true, position: 'top', labels: { boxWidth: 12, padding: 16 } },
          tooltip: {
            ...tooltipDefaults(),
            callbacks: {
              label: ctx => ` ${ctx.dataset.label}: $${ctx.parsed.y.toFixed(2)}`,
            },
          },
        },
        scales: {
          x: {
            grid:   { color: 'rgba(148,163,184,0.1)' },
            ticks:  { maxTicksLimit: 10, maxRotation: 0 },
          },
          y: {
            position: 'left',
            grid:     { color: 'rgba(148,163,184,0.1)' },
            ticks:    { callback: v => `$${v}` },
          },
          y2: {
            position: 'right',
            grid:     { drawOnChartArea: false },
            ticks:    { callback: v => `$${v}` },
          },
        },
      },
    };

    upsertChart('revenueChart', cfg);
  }

  /* ── Revenue by category doughnut ───────────────────────────── */
  function renderCategoryChart(data) {
    const ctx = getCtx('categoryChart');
    if (!ctx) return;

    if (!data.labels.length) {
      showEmpty('categoryChart', 'No category data yet');
      return;
    }

    const total = data.values.reduce((a, b) => a + b, 0);

    upsertChart('categoryChart', {
      type: 'doughnut',
      data: {
        labels:   data.labels,
        datasets: [{
          data:            data.values,
          backgroundColor: CAT_PALETTE.slice(0, data.labels.length),
          borderWidth:     2,
          borderColor:     '#ffffff',
          hoverOffset:     6,
        }],
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        cutout: '65%',
        plugins: {
          legend: {
            display:  true,
            position: 'right',
            labels:   { boxWidth: 12, padding: 12, font: { size: 12 } },
          },
          tooltip: {
            ...tooltipDefaults(),
            callbacks: {
              label: ctx => {
                const pct = ((ctx.parsed / total) * 100).toFixed(1);
                return ` ${ctx.label}: $${ctx.parsed.toFixed(2)} (${pct}%)`;
              },
            },
          },
        },
      },
    });

    // Centre label (total)
    setCentreLabel('categoryChart', `$${total.toFixed(0)}\ntotal`);
  }

  /* ── Top products horizontal bar ────────────────────────────── */
  function renderTopProductsChart(products) {
    const ctx = getCtx('topProductsChart');
    if (!ctx) return;

    if (!products.length) {
      showEmpty('topProductsChart', 'No sales data yet');
      return;
    }

    const labels  = products.map(p => p.name);
    const revenue = products.map(p => p.revenue);
    const units   = products.map(p => p.units_sold);

    upsertChart('topProductsChart', {
      type: 'bar',
      data: {
        labels,
        datasets: [
          {
            label:           'Revenue ($)',
            data:            revenue,
            backgroundColor: COLORS.blue,
            borderRadius:    5,
            borderSkipped:   false,
            yAxisID:         'y',
          },
          {
            label:           'Units Sold',
            data:            units,
            backgroundColor: COLORS.green,
            borderRadius:    5,
            borderSkipped:   false,
            yAxisID:         'y2',
          },
        ],
      },
      options: {
        indexAxis: 'y',
        responsive: true,
        maintainAspectRatio: false,
        interaction: { mode: 'index', intersect: false },
        plugins: {
          legend: { display: true, position: 'top', labels: { boxWidth: 12 } },
          tooltip: {
            ...tooltipDefaults(),
            callbacks: {
              label: ctx => ctx.dataset.yAxisID === 'y'
                ? ` Revenue: $${ctx.parsed.x.toFixed(2)}`
                : ` Units: ${ctx.parsed.x}`,
            },
          },
        },
        scales: {
          x:  { grid: { color: 'rgba(148,163,184,0.1)' }, ticks: { callback: v => `$${v}` } },
          y:  { grid: { display: false } },
          y2: { display: false },
        },
      },
    });
  }

  /* ── Stock timeline stacked area ────────────────────────────── */
  function renderStockChart(data) {
    const ctx = getCtx('stockChart');
    if (!ctx) return;

    upsertChart('stockChart', {
      type: 'bar',
      data: {
        labels:   data.labels,
        datasets: [
          {
            label:           'Harvested',
            data:            data.harvest,
            backgroundColor: 'rgba(34,197,94,0.75)',
            borderRadius:    3,
            stack:           'stock',
          },
          {
            label:           'Ordered Out',
            data:            data.ordered,
            backgroundColor: 'rgba(37,99,235,0.75)',
            borderRadius:    3,
            stack:           'out',
          },
          {
            label:           'Spoilage',
            data:            data.spoilage,
            backgroundColor: 'rgba(239,68,68,0.75)',
            borderRadius:    3,
            stack:           'out',
          },
        ],
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        interaction: { mode: 'index', intersect: false },
        plugins: {
          legend: { display: true, position: 'top', labels: { boxWidth: 12, padding: 14 } },
          tooltip: { ...tooltipDefaults() },
        },
        scales: {
          x: { grid: { display: false }, ticks: { maxTicksLimit: 10 } },
          y: { grid: { color: 'rgba(148,163,184,0.1)' }, beginAtZero: true },
        },
      },
    });
  }

  /* ── Order status doughnut ──────────────────────────────────── */
  function renderOrderStatusChart(data) {
    const ctx = getCtx('orderStatusChart');
    if (!ctx) return;

    if (!data.labels.length) {
      showEmpty('orderStatusChart', 'No orders yet');
      return;
    }

    const bgColors = data.labels.map(l => STATUS_COLORS[l] || COLORS.gray);

    upsertChart('orderStatusChart', {
      type: 'doughnut',
      data: {
        labels:   data.labels,
        datasets: [{
          data:            data.values,
          backgroundColor: bgColors,
          borderWidth:     2,
          borderColor:     '#ffffff',
          hoverOffset:     6,
        }],
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        cutout: '60%',
        plugins: {
          legend: {
            display:  true,
            position: 'right',
            labels:   { boxWidth: 12, padding: 10, font: { size: 12 } },
          },
          tooltip: {
            ...tooltipDefaults(),
            callbacks: {
              label: ctx => ` ${ctx.label}: ${ctx.parsed} order${ctx.parsed !== 1 ? 's' : ''}`,
            },
          },
        },
      },
    });
  }

  /* ── Low stock alert list ───────────────────────────────────── */
  function renderLowStockAlerts(alerts) {
    const container = document.getElementById('lowStockList');
    if (!container) return;

    if (!alerts.length) {
      container.innerHTML = `
        <div style="text-align:center;padding:24px;color:var(--gray-400);">
          <i class="ph ph-check-circle" style="font-size:28px;display:block;margin-bottom:6px;"></i>
          All products have healthy stock levels ✓
        </div>`;
      return;
    }

    container.innerHTML = alerts.map(a => `
      <div class="alert-row ${a.urgency}" data-product-id="${a.product_id}">
        <div style="display:flex;align-items:center;gap:10px;">
          <div class="alert-icon">${a.urgency === 'critical' ? '🔴' : '🟡'}</div>
          <div>
            <div class="alert-name">${a.name}</div>
            <div class="alert-stock">${a.stock} ${a.unit} remaining</div>
          </div>
        </div>
        <a href="/farmer/products/${a.product_id}/edit" class="btn btn-sm btn-outline"
           style="font-size:11px;padding:4px 10px;">
          Restock
        </a>
      </div>
    `).join('');
  }

  /* ── Helpers ────────────────────────────────────────────────── */
  function getCtx(id) {
    const canvas = document.getElementById(id);
    return canvas ? canvas.getContext('2d') : null;
  }

  function upsertChart(id, config) {
    if (charts[id]) {
      charts[id].destroy();
    }
    const canvas = document.getElementById(id);
    if (!canvas) return;
    charts[id] = new Chart(canvas.getContext('2d'), config);
  }

  function setText(id, value) {
    const el = document.getElementById(id);
    if (el) el.textContent = value;
  }

  function showEmpty(canvasId, msg) {
    const canvas = document.getElementById(canvasId);
    if (!canvas) return;
    const parent = canvas.parentElement;
    canvas.style.display = 'none';
    parent.innerHTML += `
      <div style="display:flex;flex-direction:column;align-items:center;justify-content:center;
                  height:100%;color:var(--gray-400);font-size:13px;gap:6px;padding:20px;text-align:center;">
        <i class="ph ph-chart-bar" style="font-size:32px;opacity:0.3;"></i>
        ${msg}
      </div>`;
  }

  function setCentreLabel(canvasId, text) {
    // We use the afterDraw plugin approach — handled via CSS overlay
    const wrap = document.getElementById(`${canvasId}-centre`);
    if (wrap) wrap.textContent = text;
  }

  function setLoadingState(loading) {
    document.querySelectorAll('.chart-loading').forEach(el => {
      el.style.display = loading ? 'flex' : 'none';
    });
    document.querySelectorAll('.chart-card canvas').forEach(el => {
      el.style.opacity = loading ? '0.3' : '1';
      el.style.transition = 'opacity 0.3s';
    });
  }

  function showError(msg) {
    const el = document.getElementById('analytics-error');
    if (el) { el.textContent = msg; el.style.display = 'block'; }
  }

  function updateTimestamp(iso) {
    const el = document.getElementById('lastUpdated');
    if (el && iso) {
      const d = new Date(iso + 'Z');
      el.textContent = `Updated ${d.toLocaleTimeString()}`;
    }
  }

  /* ── Period selector ────────────────────────────────────────── */
  function initPeriodSelector() {
    document.querySelectorAll('[data-period]').forEach(btn => {
      btn.addEventListener('click', async function () {
        document.querySelectorAll('[data-period]').forEach(b => b.classList.remove('active'));
        this.classList.add('active');
        const days = parseInt(this.dataset.period, 10);
        // Update URL without reload
        history.replaceState({}, '', `?days=${days}`);
        // Update subtitle
        const sub = document.getElementById('period-subtitle');
        if (sub) sub.textContent = `Last ${days} days`;
        // Fetch + re-render
        const data = await fetchAnalytics(days);
        renderAll(data);
      });
    });
  }

  /* ── Export CSV ─────────────────────────────────────────────── */
  function exportCSV(type) {
    const days = new URLSearchParams(location.search).get('days') || 30;
    window.open(`/farmer/api/analytics?days=${days}&format=csv&type=${type}`, '_blank');
  }
  window.exportCSV = exportCSV;

  /* ── Init ───────────────────────────────────────────────────── */
  async function init() {
    initPeriodSelector();
    const days = parseInt(new URLSearchParams(location.search).get('days') || '30', 10);
    const data = await fetchAnalytics(days);
    renderAll(data);

    // Auto-refresh every 5 minutes
    setInterval(async () => {
      const d = parseInt(new URLSearchParams(location.search).get('days') || '30', 10);
      const refreshed = await fetchAnalytics(d);
      renderAll(refreshed);
    }, 5 * 60 * 1000);
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init);
  } else {
    init();
  }

})();
