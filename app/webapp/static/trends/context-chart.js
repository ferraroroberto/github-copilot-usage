/* Context %: the trend's median and peak per bucket, its model and project filters, and one
 * session's curve request by request (docs/context-usage.md holds the definition).
 *
 * The figures and the unknowns are the server's: a bucket or a request with no known context %
 * is a gap, never a zero. The two dashed lines are the 20% and 30% marks the session counts use.
 */

/* global Chart */

import { seriesColor } from '../breakdown/models.js';
import { esc } from '../shared/rows.js';

const MARKS = [20, 30];
const CHART_FONT = 12;

export const fmtPct = (v) => (v === null || v === undefined ? '—' : v + '%');

// "ctx 34/12%" (peak/average) for a list row, short enough to leave a phone room for the project;
// "ctx unknown" with no figure.
export function contextWords(s) {
  return s.context_peak_pct === null || s.context_peak_pct === undefined
    ? 'ctx unknown'
    : 'ctx ' + Math.round(s.context_peak_pct) + '/' + Math.round(s.context_avg_pct) + '%';
}

export function contextSummary(s) {
  if (s.context_peak_pct === null) {
    return 'Context unknown: no request has both a known model window and a single-call prompt figure.';
  }
  const parts = [
    'Context peak ' + fmtPct(s.context_peak_pct), 'average ' + fmtPct(s.context_avg_pct),
    s.context_above_20 + ' of ' + s.context_requests + ' requests above 20%', s.context_above_30 + ' above 30%',
  ];
  if (s.context_unknown_requests) parts.push(s.context_unknown_requests + ' unknown');
  return parts.join(' · ') + '.';
}

// A reference line at one mark: muted, dashed, no points and no tooltip entry.
function markLine(length, mark, color) {
  return {
    label: mark + '% mark', data: new Array(length).fill(mark), borderColor: color,
    borderDash: [4, 4], borderWidth: 1, pointRadius: 0, pointHoverRadius: 0, isMark: true,
  };
}

function lineOptions(cssVar, label, { footer, onClick } = {}) {
  const tick = cssVar('--fg-muted');
  return {
    responsive: true,
    maintainAspectRatio: false,
    interaction: { mode: 'index', intersect: false },
    onClick,
    scales: {
      x: { grid: { display: false }, ticks: { color: tick, font: { size: CHART_FONT }, maxRotation: 0, autoSkip: true, maxTicksLimit: 6 } },
      y: {
        beginAtZero: true,
        suggestedMax: MARKS[MARKS.length - 1] + 5,
        grid: { color: cssVar('--border-muted') },
        ticks: { color: tick, font: { size: CHART_FONT }, callback: (v) => v + '%' },
      },
    },
    plugins: {
      legend: {
        position: 'bottom',
        // The marks are named in the card's own text, not as two more legend entries.
        labels: { filter: (item, data) => !data.datasets[item.datasetIndex].isMark, color: cssVar('--fg'), boxWidth: 10, boxHeight: 10, padding: 12, font: { size: CHART_FONT }, usePointStyle: true },
      },
      tooltip: { filter: (item) => !item.dataset.isMark && item.parsed.y != null, callbacks: { label, footer } },
    },
  };
}

function contextLine(data, label, color, extra) {
  return { label, data, borderColor: color, backgroundColor: color, borderWidth: 2, tension: 0.3, pointRadius: 3, pointHoverRadius: 5, ...extra };
}

/** Median and peak per bucket; `env` carries the chart helpers, `onClick` focuses a bucket. */
export function contextTrendConfig(env, ts, labels, footer, onClick) {
  const theme = env.currentTheme();
  const muted = env.cssVar('--fg-muted');
  const value = (b, field) => (b.coverage === 'none' || !b.context ? null : b.context[field]);
  return {
    type: 'line',
    data: {
      labels,
      datasets: [
        contextLine(ts.map((b) => value(b, 'context_median_pct')), 'Median', seriesColor(theme, 0), { pointStyle: 'circle' }),
        contextLine(ts.map((b) => value(b, 'context_peak_pct')), 'Peak', seriesColor(theme, 1), { pointStyle: 'rectRot', borderDash: [10, 4] }),
        ...MARKS.map((m) => markLine(labels.length, m, muted)),
      ],
    },
    options: lineOptions(env.cssVar, (ctx) => {
      const c = ts[ctx.dataIndex].context;
      return ' ' + ctx.dataset.label + ': ' + fmtPct(ctx.parsed.y) + ' (' + c.context_requests + ' requests, '
        + c.context_unknown_requests + ' unknown)';
    }, { footer, onClick }),
  };
}

// The model and project selects, refilled only when the options change so an open list is not rebuilt.
export function paintContextFilters($, state) {
  const options = (state.summary && state.summary.context_options) || { models: [], projects: [] };
  [['context-model', 'All models', options.models, state.contextModel],
    ['context-project', 'All projects', options.projects, state.contextProject]].forEach(([id, all, list, chosen]) => {
    const select = $(id);
    const html = `<option value="">${all}</option>` + list.map((o) => `<option value="${esc(o.value)}">${esc(o.label)}</option>`).join('');
    if (select.dataset.options !== html) {
      select.innerHTML = html;
      select.dataset.options = html;
    }
    select.value = chosen;
  });
}

const TREND_MARKUP = `
    <h3 class="chart-title">Context window use</h3>
    <p class="footnote">Median and peak share of the model's window filled by one call; the dashed lines mark 20% and 30%. A request with no known figure is left out, never counted as 0.</p>
    <div class="context-filters">
      <select data-track="context-filter-model" class="select-native" id="context-model" aria-label="Context model"><option value="">All models</option></select>
      <select data-track="context-filter-project" class="select-native" id="context-project" aria-label="Context project"><option value="">All projects</option></select>
    </div>
    <div class="chart-wrap"><canvas id="chart-context"></canvas></div>`;

const SESSION_MARKUP = `
    <h3 class="chart-title">Context window use</h3>
    <p class="footnote" id="sd-context-note"></p>
    <div class="chart-wrap" id="sd-context-wrap" hidden><canvas id="sd-context-chart"></canvas></div>`;

/** Add the trend chart to the charts card and the session's curve to its sheet. */
export function mountContext($) {
  $('charts-card').insertAdjacentHTML('beforeend', TREND_MARKUP);
  $('sd-mix').insertAdjacentHTML('afterend', SESSION_MARKUP);
}

let sessionChart = null;

/** One session's context %, request by request; hidden when no request has a figure. */
export function renderSessionContext({ $, currentTheme, cssVar, fmtDay, fmtTime }, detail) {
  const requests = detail.requests_detail || [];
  $('sd-context-note').textContent = contextSummary(detail);
  if (sessionChart) sessionChart.destroy();
  sessionChart = null;
  const known = detail.context_peak_pct !== null;
  $('sd-context-wrap').hidden = !known;
  if (!known) return;
  const labels = requests.map((_r, i) => String(i + 1));
  sessionChart = new Chart($('sd-context-chart'), {
    type: 'line',
    data: {
      labels,
      datasets: [
        contextLine(requests.map((r) => r.context_pct), 'Context used', seriesColor(currentTheme(), 0), { tension: 0 }),
        ...MARKS.map((m) => markLine(labels.length, m, cssVar('--fg-muted'))),
      ],
    },
    options: lineOptions(cssVar, (ctx) => {
      const r = requests[ctx.dataIndex];
      return ' ' + fmtPct(ctx.parsed.y) + ' · ' + (r.model_label || r.model) + ' · ' + fmtDay(r.ts) + ' ' + fmtTime(r.ts);
    }),
  });
}
