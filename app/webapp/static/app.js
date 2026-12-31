/* github-copilot-usage dashboard.
 *
 * Polls /api/summary every 30 s (plus /api/sessions and the optional
 * /api/billing). Charts are Chart.js (vendored — no CDN so it works behind
 * corporate proxies).
 *
 * Model colors (provider family hue, one lightness step per rank) and their
 * validation live in models.js. Stacked segments carry a 2px surface gap as
 * the secondary encoding.
 */

import { bindDateRow } from './_vendored/controls/row-control/date-row.js';
import { bindNumberRow, showNumberRow } from './_vendored/controls/row-control/number-row.js';
import { buildReadoutText } from './_vendored/shell/page-foot/page-foot.js';
import { initRestartSheet } from './_vendored/shell/page-foot/restart-sheet.js';
import { initStartupUpdate } from './_vendored/shell/page-foot/startup-update.js';
import { bindAutoUpdate } from './_vendored/shell/auto-update/auto-update.js';
import { initUsageLog } from './_vendored/data/usage-log/usage-log.js';
import { bindFullscreen } from './_vendored/shell/fullscreen/fullscreen.js';
import { initNavTabs } from './_vendored/shell/nav/nav-tabs.js';
import { renderHeadStatus } from './_vendored/shell/home-head/home-head.js';
import { showToast as showFleetToast, hideToast as hideFleetToast } from './_vendored/surfaces/toast/toast.js';
import { createRowMenu } from './_vendored/controls/row-menu/row-menu.js';
import { startPoll } from './_vendored/data/poll/poll.js';
import { esc } from './shared/rows.js';
import { initRequests } from './breakdown/requests.js';
import { commitUrl, composeUrl, readDash, readSessionModel } from './shared/url-state.js';
import { initRequestList, renderRequestList } from './breakdown/request-list.js';
import { initInsights, refreshInsights, renderDiagnostics } from './overview/insights.js';
import { initSessions } from './sessions/sessions.js';
import { initBilling } from './overview/billing.js';
import { initFeatures } from './settings/features.js';
import { initHealthCheck } from './settings/health-check.js';
import { initDataStructureSettings } from './settings/data-structure.js';
import { initSecuritySettings } from './settings/security.js';
import { installSignInGate } from './shared/sign-in-gate.js';
import { createModelColors, initModelSettings, summarizeModelSettings } from './breakdown/models.js';
import { createCharts } from './trends/charts.js';
import { initSections } from './shared/sections.js';
import { DEFAULT_PERIOD, DEFAULT_SORT, initFilters } from './sessions/filters.js';
import { createLoadToast } from './shared/load-toast.js';
import { initSessionName } from './sessions/session-name.js';
import { fetchTrend, initTimeline, render as renderTimeline, trendKey } from './trends/timeline.js';
import { mountContext, renderSessionContext } from './trends/context-chart.js';
import { cacheLine, fmtNum, fmtTok, tokBreakdown, unknownTokensNote } from './shared/tokens.js';

// Before the first request: a device that is not this PC meets the sign-in sheet on its first 401.
installSignInGate();

// Local-only usage log (views, taps, device class); same-origin, no content recorded. It runs only
// while its feature block is on, and switching the block starts or stops it with no reload.
const NO_USAGE = { trackView() {}, stop() {} };
let usage = NO_USAGE;
function syncUsageLog() {
  const on = features.isOn('usage_log');
  if (on && usage === NO_USAGE) {
    usage = initUsageLog();
  } else if (!on && usage !== NO_USAGE) {
    usage.stop();
    usage = NO_USAGE;
  }
}

const POLL_MS = 30_000;

const state = {
  period: DEFAULT_PERIOD,
  summary: null,
  sessions: null,       // the /api/sessions answer: its rows, model options and resolved model
  sessionModel: '',     // the model the Sessions list is narrowed to; '' is every model
  sessionsSort: DEFAULT_SORT,
  sessionsExpanded: false,
  trendOffset: 0,       // how many trend windows back the charts are stepped
  trend: null,          // the window fetched for that offset or context filter; null while the summary's is open
  contextModel: '',     // the model the context trend is narrowed to; '' is every model
  contextProject: '',   // the project it is narrowed to; '' is every project
  returnPeriod: null,   // the period a focused date range goes back to
};

const $ = (id) => document.getElementById(id);

// ---------------------------------------------------------------------------
// Theme
// ---------------------------------------------------------------------------

function currentTheme() {
  return document.documentElement.getAttribute('data-theme') === 'dark' ? 'dark' : 'light';
}

$('theme-toggle').addEventListener('click', () => {
  const next = currentTheme() === 'dark' ? 'light' : 'dark';
  document.documentElement.setAttribute('data-theme', next);
  localStorage.setItem('copilot-usage.theme', next);
  if (state.summary) {   // re-resolve palette + axis colors, and the table swatches that share them
    renderCharts();
    renderModelTable(state.summary.by_model || []);
  }
});

// ---------------------------------------------------------------------------
// Text size — the zoom-lock escape (the pre-paint stamp lives in index.html)
// ---------------------------------------------------------------------------

const TEXT_SIZES = ['small', 'default', 'large'];

function paintTextSize() {
  const size = document.documentElement.dataset.textsize || 'default';
  document.querySelectorAll('#set-textsize [data-textsize]').forEach((btn) => {
    const on = btn.dataset.textsize === size;
    btn.setAttribute('aria-pressed', String(on));
  });
}

$('set-textsize').addEventListener('click', (e) => {
  const btn = e.target.closest('[data-textsize]');
  if (!btn || !TEXT_SIZES.includes(btn.dataset.textsize)) return;
  document.documentElement.dataset.textsize = btn.dataset.textsize;
  try { localStorage.setItem('copilot-usage.textsize', btn.dataset.textsize); } catch { /* applies for this view only */ }
  paintTextSize();
  toast('Text size: ' + btn.textContent.trim().toLowerCase());
});
paintTextSize();
bindFullscreen($('fullscreenRow'), 'copilot-usage');

// ---------------------------------------------------------------------------
// Formatting
// ---------------------------------------------------------------------------

function fmtCredits(n) {
  if (n === undefined || n === null) return '—';
  n = Number(n);
  return n.toLocaleString(undefined, { maximumFractionDigits: n >= 100 ? 0 : 2 });
}

function fmtUsd(n) {
  if (n === undefined || n === null) return '';
  return '$' + Number(n).toFixed(2);
}

function fmtTime(iso) {
  try {
    return new Date(iso).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
  } catch { return ''; }
}

function fmtDay(iso) {
  try {
    return new Date(iso).toLocaleDateString([], { month: 'short', day: 'numeric' });
  } catch { return ''; }
}

// A status line can name an environment variable or the .env file (the server's own reason text);
// each name is drawn as inline code, never as ordinary prose.
const ENV_NAME = /\b[A-Z][A-Z0-9]*(?:_[A-Z0-9]+)+\b|\.env\b/g;
function setNote(el, text) {
  el.innerHTML = esc(text).replace(ENV_NAME, '<code>$&</code>');
}

function cssVar(name) {
  return getComputedStyle(document.documentElement).getPropertyValue(name).trim();
}

// What the server last confirmed; a failed save puts the field back to this.
let settings = {
  monthly_credits: 0, cycle_reset_day: 1, extra_roots: [],
  model_aliases: {}, model_colors: {},
};

const colors = createModelColors(() => settings.model_colors || {}, currentTheme);

// ---------------------------------------------------------------------------
// Fetch + poll
// ---------------------------------------------------------------------------

async function jsonApi(url, opts) {
  const resp = await fetch(url, opts);
  if (!resp.ok) throw new Error('HTTP ' + resp.status);
  return resp.json();
}

// The restart and password sheets read a POST's status themselves (a refusal is an answer, not an error).
async function postAnswer(url, body) {
  const res = await fetch(url, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
  let data = null;
  try { data = await res.json(); } catch (e) { data = null; }
  return { status: res.status, body: data };
}

// ---------------------------------------------------------------------------
// Page header: the tab's title, the live context line and the freshness readout
// ---------------------------------------------------------------------------

const TAB_ICONS = { overview: 'i-gauge', trends: 'i-activity', breakdown: 'i-layout-grid', sessions: 'i-messages-square' };
const PERIOD_NAMES = { today: 'Today', week: 'This week', month: 'This month', cycle: 'This billing cycle', all: 'All time' };

function paintHeader(tab) {
  const button = document.querySelector(`.tabs .tab[data-tab="${tab}"]`);
  $('head-title').textContent = button ? button.textContent.trim() : '';
  $('head-icon').setAttribute('href', '#' + (TAB_ICONS[tab] || 'i-gauge'));
}

// The context line names the period on show; a failed read keeps the last figures and says so.
function paintHeadStatus(failed) {
  const fallback = PERIOD_NAMES[state.period] || $('focus-label').textContent;
  renderHeadStatus($('head-status'), failed ? [{ text: 'Live data unavailable', tone: 'danger' }] : [], fallback);
}

function paintFreshness(at) {
  const time = at.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
  $('freshness').textContent = time;
  $('menu-btn').setAttribute('aria-label', 'Updated ' + time + '. Refresh options');
}

// Loads are numbered as they start. A response is drawn only while no newer load has been drawn,
// so a slow poll never paints over a newer visibility, period or refresh-menu load.
let loadSeq = 0;
let drawnSeq = 0;
let loadsInFlight = 0;
let lastLoadedAt = 0;   // when a load last succeeded; 0 until the first one lands

// Only a period the user switched to announces itself; a poll or a refresh-menu load stays quiet.
async function refresh({ announce = false } = {}) {
  const period = encodeURIComponent(state.period);
  const key = trendKey(state);
  const seq = ++loadSeq;
  loadsInFlight += 1;
  if (announce) loadToast.begin(seq);
  try {
    const [summary, sessions, trend] = await Promise.all([
      jsonApi('/api/summary?period=' + period),
      jsonApi('/api/sessions?period=' + period
        + (state.sessionModel ? '&model=' + encodeURIComponent(state.sessionModel) : '')),
      fetchTrend(state),
    ]);
    if (seq > drawnSeq) {
      drawnSeq = seq;
      state.summary = summary;
      state.sessions = sessions;
      if (key === trendKey(state)) state.trend = trend;
      render();
      lastLoadedAt = Date.now();
      paintFreshness(new Date());
      paintHeadStatus(false);
      loadToast.drawn(seq);
    }
  } catch (exc) {
    if (seq > drawnSeq) paintHeadStatus(true);   // a failure of a superseded load says nothing new
    loadToast.failed(seq);
    console.error(exc);
  } finally {
    loadsInFlight -= 1;
  }
  refreshSideCards();
}

// The insights and billing cards load after the main data. A load that lands while the tab is hidden
// (a tick that began just before the hide) must not send them: the return tick sends them instead.
let sideCardsPending = false;
function refreshSideCards() {
  if (document.hidden) {
    sideCardsPending = true;
    return;
  }
  sideCardsPending = false;
  refreshInsights();
  billing.fetch().catch(() => {});
}

// The poll helper arms nothing while the tab is hidden and ticks once on the return, so the figures
// can be older than one poll on return. A tick that finds the view fresh, or a load already running,
// has nothing to load; a stale view loads once. The tolerance keeps a tick that fires a hair early
// (timer jitter) from being skipped for a whole interval.
const TICK_JITTER_MS = 1_000;
function refreshWhenStale() {
  if (loadsInFlight > 0) return undefined;
  if (Date.now() - lastLoadedAt < POLL_MS - TICK_JITTER_MS) {
    if (sideCardsPending) refreshSideCards();
    return undefined;
  }
  return refresh();
}

// ---------------------------------------------------------------------------
// Render
// ---------------------------------------------------------------------------

function render() {
  const s = state.summary;
  if (!s) return;
  colors.setMeta(s.model_meta);
  colors.seed(s.by_model || []);
  renderTiles(s);
  renderBudget(s.budget, s.coverage);
  renderCharts();
  renderTimeline(state);
  renderMix(s.prompt_mix || [], $('mix-card'), $('mix-bars'));
  renderModelTable(s.by_model || []);
  renderProjectTable(s.by_project || [], s.by_mode || []);
  sessionList.render();
  filters.paint();   // the badge names the model as the answer lists it
  renderSources(s.sources || []);
  $('export-link').href = '/api/export.csv?period=' + encodeURIComponent(state.period);
  // An empty period offers the way forward unless it already spans every record.
  document.querySelectorAll('[data-show-all]').forEach((b) => { b.hidden = state.period === 'all'; });
}

const TILE_VALUES = ['t-credits', 't-requests', 't-in', 't-out'];
const TILE_NOTES = ['t-usd', 't-avg', 't-in-sub', 't-out-sub'];

// A period the telemetry start date does not reach has no figures, which is not the same as zero.
function blankTiles() {
  TILE_VALUES.forEach((id) => { $(id).textContent = '—'; });
  TILE_NOTES.forEach((id) => { $(id).textContent = ''; });
  $('t-in').title = '';
  $('d-credits').hidden = true;
  $('d-requests').hidden = true;
}

function renderTiles(s) {
  if (s.coverage && s.coverage.state === 'none') { blankTiles(); return; }
  const t = s.totals || {};
  $('t-credits').textContent = fmtCredits(t.credits);
  $('t-usd').textContent = t.credits ? '≈ ' + fmtUsd(t.usd) : '';
  $('t-requests').textContent = fmtNum(t.requests);
  $('t-avg').textContent = [
    t.billed_requests ? fmtCredits(t.avg_credits_per_request) + ' cr/req' : '',
    t.estimated_requests ? fmtNum(t.estimated_requests) + ' estimated' : '',
  ].filter(Boolean).join(' · ');
  $('t-in').textContent = fmtTok(t.prompt_tokens);
  $('t-in').title = tokBreakdown(t);
  $('t-out').textContent = fmtTok(t.completion_tokens);
  $('t-in-sub').textContent = [
    cacheLine(t) || (t.requests && t.prompt_tokens != null
      ? '~' + fmtTok(t.prompt_tokens / Math.max(t.requests - (t.unknown_token_requests || 0), 1)) + ' per request' : ''),
    unknownTokensNote(t),
  ].filter(Boolean).join(' · ');
  $('t-out-sub').textContent = [
    t.errors ? t.errors + ' failed req (' + fmtCredits(t.error_credits) + ' cr)' : '',
    t.tokens_per_credit == null ? '' : fmtTok(t.tokens_per_credit) + ' effective tok/credit',
  ].filter(Boolean).join(' · ');

  renderDelta($('d-credits'), t.credits, s.prev_totals && s.prev_totals.credits);
  renderDelta($('d-requests'), t.requests, s.prev_totals && s.prev_totals.requests);
}

function renderDelta(el, curr, prev) {
  if (!el) return;
  if (prev === undefined || prev === null || state.period === 'all' || state.period === 'cycle') {
    el.hidden = true;
    return;
  }
  curr = Number(curr) || 0; prev = Number(prev) || 0;
  if (prev === 0) {
    el.hidden = !(curr > 0);
    el.className = 'delta up';
    el.textContent = 'new';
    return;
  }
  const pct = Math.round(((curr - prev) / prev) * 100);
  el.hidden = false;
  el.className = pct > 0 ? 'delta up' : pct < 0 ? 'delta down' : 'delta';
  el.textContent = (pct > 0 ? '+' : '') + pct + '% vs prev';
}

// ---- budget ----

function budgetNote(b, startDate) {
  const note = $('budget-note');
  if (!note.dataset.base) note.dataset.base = note.textContent;
  const from = startDate ? fmtDay(startDate + 'T00:00:00') : '';
  if (b.coverage === 'none') return 'No telemetry counted this cycle: it ends before your telemetry start date, ' + from + '.';
  if (b.coverage === 'partial') {
    return note.dataset.base + ' Partial coverage: counting from ' + from + '; earlier requests in this cycle are left out.';
  }
  return note.dataset.base;
}

const RISK_LABEL = { attention: 'Attention', warning: 'Warning', critical: 'Critical' };

function renderBudget(b, coverage) {
  if (!b) { $('budget-card').hidden = true; return; }
  $('budget-card').hidden = false;
  $('budget-note').textContent = budgetNote(b, coverage && coverage.start_date);
  $('budget-range').textContent = fmtDay(b.cycle_start) + ' – ' + fmtDay(b.cycle_end)
    + ' · day ' + b.days_elapsed + '/' + b.days_total;

  const pct = Math.min(100, b.used_pct || 0);
  const fill = $('budget-fill');
  fill.style.width = pct + '%';
  const risk = b.risk || 'none';
  fill.className = 'budget-fill' + (risk === 'none' ? '' : ' ' + risk);
  // The level is spelled out as text beside the used figure, never left to the meter's colour.
  const chip = $('budget-risk');
  chip.hidden = risk === 'none';
  chip.className = 'sev sev-' + risk;
  chip.textContent = RISK_LABEL[risk] || '';

  const marker = $('budget-today-marker');
  marker.style.left = Math.min(100, (b.days_elapsed / b.days_total) * 100) + '%';

  $('budget-used').textContent =
    fmtCredits(b.used_credits) + ' / ' + fmtNum(b.allowance_credits)
    + ' credits (' + (b.used_pct ?? 0) + '%)';
  $('budget-projection').textContent =
    'projected ' + fmtCredits(b.projected_credits) + ' (' + (b.projected_pct ?? 0) + '%) by cycle end';
}

// ---- charts ----

const renderCharts = createCharts({ $, state, colors, currentTheme, cssVar, fmtCredits, fmtTok });

// ---- prompt mix ----

function renderMix(mix, card, container) {
  if (!mix.length) { card.hidden = true; return; }
  card.hidden = false;
  // Each row is a button: it opens the drill-down for that label (see insights.js).
  container.innerHTML = mix.map((row) => `
    <button data-track="context-open-label" class="mix-row mix-pick" type="button" data-label="${esc(row.label)}" aria-haspopup="dialog">
      <span class="mix-top">
        <span>${esc(row.label)}</span>
        <span class="pct">${row.pct}% · ~${fmtTok(row.est_tokens)} tok</span>
      </span>
      <span class="mix-track"><span class="mix-fill" style="width:${Math.min(100, row.pct)}%"></span></span>
    </button>`).join('');
}

// ---- tables ----

// A grouped row's hover names every spelling it holds; a single spelling is just the name.
function modelTitle(r) {
  const raw = r.raw_models || [];
  return raw.length > 1 ? r.model + ' — also logged as: ' + raw.filter((n) => n !== r.model).join(', ') : r.model;
}

function renderModelTable(rows) {
  const tbody = $('model-table').querySelector('tbody');
  $('model-empty').hidden = rows.length > 0;
  tbody.innerHTML = rows.map((r) => `
    <tr>
      <td class="td-trunc" title="${esc(modelTitle(r))}"><button type="button" class="model-link" data-track="model-sessions" data-model="${esc(r.model_key)}" aria-label="Sessions that used ${esc(r.model)}"><span class="model-dot" style="background:${colors.colorOf(r.model)}"></span><span class="model-name">${esc(r.model)}</span></button></td>
      <td class="num">${fmtNum(r.requests)}</td>
      <td class="num">${fmtCredits(r.credits)}</td>
      <td class="num">${r.credits_share_pct}%</td>
      <td class="num" title="${esc(tokBreakdown(r))}">${fmtTok(r.prompt_tokens)} / ${fmtTok(r.completion_tokens)}</td>
    </tr>`).join('');
}

function renderProjectTable(rows, byMode) {
  const tbody = $('project-table').querySelector('tbody');
  $('project-empty').hidden = rows.length > 0;
  tbody.innerHTML = rows.map((r) => `
    <tr>
      <td class="td-trunc" title="${esc(r.project_path || r.project)}">${esc(r.project)}</td>
      <td class="num">${fmtNum(r.requests)}</td>
      <td class="num">${fmtCredits(r.credits)}</td>
      <td class="num" title="${esc(tokBreakdown(r))}">${fmtTok(r.prompt_tokens)} / ${fmtTok(r.completion_tokens)}</td>
    </tr>`).join('');

  $('mode-chips').textContent = byMode
    .filter((m) => m.mode && m.mode !== 'unknown')
    .map((m) => m.mode + ' ' + fmtNum(m.requests))
    .join(' · ');
}

// ---- session sheet ----

async function openSession(sid) {
  let detail;
  try {
    detail = await jsonApi('/api/sessions/' + encodeURIComponent(sid));
  } catch { return; }
  if (detail.error) return;

  showSessionName(sid, detail);
  $('sd-title').textContent = detail.title || sid;
  $('sd-meta').textContent =
    detail.project + ' · ' + detail.ide
    + ' · ' + fmtDay(detail.first_ts) + ' ' + fmtTime(detail.first_ts) + ' – ' + fmtTime(detail.last_ts)
    + ' · ' + fmtNum(detail.requests) + ' requests · '
    + fmtCredits(detail.credits) + ' credits (≈ ' + fmtUsd(detail.usd) + ')'
    + (cacheLine(detail) ? ' · ' + cacheLine(detail) : '')
    + (unknownTokensNote(detail) ? ' · ' + unknownTokensNote(detail) : '')
    + (detail.estimated_requests
      ? ' · ' + fmtNum(detail.estimated_requests) + ' estimated (allocated from session totals, marked ~)' : '');

  renderDiagnostics($('sd-diagnostics'), detail.diagnostics);

  const mix = detail.prompt_mix || [];
  $('sd-mix').innerHTML = mix.length ? mix.map((row) => `
    <div class="mix-row">
      <div class="mix-top"><span>${esc(row.label)}</span><span class="pct">${row.pct}% · ~${fmtTok(row.est_tokens)} tok</span></div>
      <div class="mix-track"><div class="mix-fill" style="width:${Math.min(100, row.pct)}%"></div></div>
    </div>`).join('') : '';

  renderRequestList($('sd-requests'), detail.requests_detail || [], { fmtTime, fmtCredits });
  renderSessionContext({ $, currentTheme, cssVar, fmtDay, fmtTime }, detail);

  if (!$('session-dialog').open) $('session-dialog').showModal();
}

initRequestList($('sd-requests'));
$('sd-close').addEventListener('click', () => $('session-dialog').close());

// ---- sources ----

function renderSources(sources) {
  $('source-list').innerHTML = sources.map((s) => `
    <li>
      <span class="source-ide">${esc(s.ide)}</span>
      <span class="badge">${esc(s.kind)}</span>
      <span class="muted">${fmtNum(s.session_files)} session file${s.session_files === 1 ? '' : 's'} · ${fmtNum(s.requests)} requests${s.last_activity ? ' · last ' + fmtDay(s.last_activity) + ' ' + fmtTime(s.last_activity) : ''}</span>
      <span class="source-path">${esc(s.path)}</span>
      ${s.usage_note ? `<span class="muted">${esc(s.usage_note)}</span>` : ''}
      ${s.duplicates_ignored > 0 ? `<span class="muted">${fmtNum(s.duplicates_ignored)} duplicate request${s.duplicates_ignored === 1 ? '' : 's'} ignored: the same chat log is also read from another folder.</span>` : ''}
    </li>`).join('') || '<li><span class="muted">No Copilot data locations found.</span></li>';
}

// ---------------------------------------------------------------------------
// Period switching
// ---------------------------------------------------------------------------

// Also the way a tapped chart bucket focuses the dashboard: the period is then a date range, which
// lights no button of the segmented control. A change adds a history entry; one that Back or
// Forward asked for (`fromHistory`) already has its address.
function paintPeriod(period) {
  // The page's period control and the Filters & sort sheet's copy always agree.
  document.querySelectorAll('#period-seg button, #filters-period button').forEach((b) => b.setAttribute('aria-pressed', String(b.dataset.period === period)));
  filters.paint();
}

function setPeriod(period, { fromHistory = false } = {}) {
  state.period = period;
  state.sessionsExpanded = false;
  state.trendOffset = 0;
  state.trend = null;
  paintPeriod(period);
  if (!fromHistory) commitUrl(composeUrl(period, null, state.sessionModel), 'push');
  refresh({ announce: true });
}

['period-seg', 'filters-period'].forEach((id) => $(id).addEventListener('click', (e) => {
  const btn = e.target.closest('button[data-period]');
  if (!btn || btn.dataset.period === state.period) return;
  state.returnPeriod = null;
  setPeriod(btn.dataset.period);
}));

document.querySelectorAll('[data-show-all]').forEach((btn) => btn.addEventListener('click', () => {
  state.returnPeriod = null;
  setPeriod('all');
}));

// ---------------------------------------------------------------------------
// Settings
// ---------------------------------------------------------------------------

// The toast element is a manual popover, so it paints in the top layer above an open modal
// dialog. Each call re-stacks it on top: a popover shown before a dialog opened sits under it.
// Where popovers are missing the vendored toast still shows by its own `hidden` state.
function toast(message, kind, opts) {
  const el = showFleetToast(message, kind, opts);
  try {
    if (el.matches(':popover-open')) el.hidePopover();
    el.showPopover();
  } catch { /* shown without the top layer */ }
  return el;
}

const loadToast = createLoadToast({ show: toast, hide: () => hideFleetToast() });

// Persist one setting. Resolves to the server's config, or null (and an error
// toast) when the write failed, so the caller can put the control back.
async function saveSetting(key, value, message) {
  try {
    const saved = await jsonApi('/api/config', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ [key]: value }),
    });
    settings = { ...settings, ...saved };
    toast(message);
    refresh();
    $('set-models-value').textContent = summarizeModelSettings(settings);
    return saved;
  } catch (exc) {
    console.error(exc);
    toast('Could not save that setting. Try again.', 'error');
    return null;
  }
}

function rootsLabel(roots) {
  if (!roots.length) return 'None';
  return roots.length === 1 ? '1 path' : roots.length + ' paths';
}

function paintSettings(cfg) {
  settings = cfg;
  showNumberRow($('set-allowance'), cfg.monthly_credits);
  showNumberRow($('set-reset'), cfg.cycle_reset_day);
  showStart(cfg.telemetry_start_date || '');
  $('set-roots-value').textContent = rootsLabel(cfg.extra_roots || []);
  $('set-models-value').textContent = summarizeModelSettings(cfg);
  const patSet = !!cfg.billing_pat_configured;
  const pat = $('set-pat-value');
  pat.textContent = patSet ? 'Configured' : 'Not set';
  if (patSet) delete pat.dataset.tone; else pat.dataset.tone = 'attention';
  // Static copy only (no user data), so innerHTML is safe and lets the env var wear the code chip.
  $('set-pat-note').innerHTML = 'Add <code>GITHUB_COPILOT_BILLING_PAT</code> to <code>.env</code> for the official billing card.';
  $('set-pat-note').hidden = patSet;
  const alertReason = cfg.pace_alert_reason;
  const alertValue = $('set-alert-value');
  alertValue.textContent = alertReason ? 'Off' : 'On';
  if (alertReason) alertValue.dataset.tone = 'attention'; else delete alertValue.dataset.tone;
  setNote($('set-alert-note'), alertReason
    ? 'Off — ' + alertReason + ', then restart. One message per cycle when the projection reaches your allowance.'
    : 'One Telegram message per cycle when the projection reaches your allowance. Chat: ' + cfg.pace_alert_chat + '.');
  // The test button is the group's one row, so the group goes with it.
  $('group-alerts').hidden = !!alertReason;
  $('alerts-group').hidden = !!alertReason;
}

const dataStructure = initDataStructureSettings($('group-alerts'));

$('settings-btn').addEventListener('click', async () => {
  try {
    paintSettings(await jsonApi('/api/config'));
    await features.load();
  } catch { /* open anyway with stale values */ }
  $('settings-dialog').showModal();
  dataStructure.refresh();
});

$('settings-close').addEventListener('click', () => $('settings-dialog').close());

// A number row checks itself when the field is left; a refused one is not saved.
function bindNumberSetting(id, key, label) {
  const el = $(id);
  bindNumberRow(el, async (value) => {
    if (!(await saveSetting(key, value, label + ' saved'))) showNumberRow(el, settings[key]);
  });
}
bindNumberSetting('set-allowance', 'monthly_credits', 'Allowance');
bindNumberSetting('set-reset', 'cycle_reset_day', 'Reset day');

// The typed field and the native picker hold the same day. The "Count every record" row only exists
// while a start date is set.
function showStart(value) {
  $('set-start').value = value;
  $('set-start-picker').value = value;
  $('set-start-clear').hidden = !value;
}

// An empty value counts every record again; the server refuses a date it cannot read.
async function saveStart(value) {
  const before = settings.telemetry_start_date || '';
  if (value === before) return;
  const saved = await saveSetting('telemetry_start_date', value,
    value ? 'Counting from ' + fmtDay(value + 'T00:00:00') : 'Counting every record');
  showStart(saved ? value : before);
}
$('set-start').addEventListener('change', () => saveStart($('set-start').value.trim()));
bindDateRow($('set-start-row'), saveStart);
$('set-start-clear').addEventListener('click', () => saveStart(''));

$('roots-open').addEventListener('click', () => {
  $('set-roots').value = (settings.extra_roots || []).join('\n');
  $('roots-dialog').showModal();
});

$('roots-close').addEventListener('click', () => $('roots-dialog').close());
$('roots-done').addEventListener('click', () => $('roots-dialog').close());

// Saves on blur and again when the sheet closes (Esc closes it without a blur);
// the second call finds nothing changed and sends nothing.
async function saveRoots() {
  const roots = $('set-roots').value.split('\n').map((l) => l.trim()).filter(Boolean);
  const before = settings.extra_roots || [];
  if (roots.join('\n') === before.join('\n')) return;
  settings = { ...settings, extra_roots: roots };
  if (await saveSetting('extra_roots', roots, 'Storage roots saved')) {
    $('set-roots-value').textContent = rootsLabel(roots);
  } else {
    settings = { ...settings, extra_roots: before };
    $('set-roots').value = before.join('\n');
  }
}
$('set-roots').addEventListener('change', saveRoots);
$('roots-dialog').addEventListener('close', saveRoots);

$('alert-test').addEventListener('click', async () => {
  try {
    const res = await jsonApi('/api/alerts/test', { method: 'POST' });
    toast(res.ok ? 'Test message delivered (Telegram message ' + res.message_id + '). Check Telegram.' : 'Not sent: ' + res.reason, res.ok ? undefined : 'error');
  } catch (exc) {
    toast('Not sent: ' + exc.message, 'error');
  }
});

// ---------------------------------------------------------------------------
// Refresh and clear cache
// ---------------------------------------------------------------------------

const menuBtn = $('menu-btn');

function refreshToast(res, force) {
  const n = fmtNum(res.requests) + ' request' + (res.requests === 1 ? '' : 's');
  if (res.joined) return 'A refresh was already running; its result is in: ' + n;
  return (force ? 'Rebuilt from the files: ' : 'Refreshed: ') + n;
}

let refreshing = false;
// One refresh at a time from this page; a second tap while one runs is ignored, and the server
// joins any that overlap from elsewhere.
async function runRefresh(force) {
  if (refreshing) return;
  refreshing = true;
  menuBtn.setAttribute('aria-busy', 'true');
  menuBtn.disabled = true;
  try {
    const res = await jsonApi('/api/refresh' + (force ? '?force=true' : ''), { method: 'POST' });
    if (!res.ok) {
      toast('Refresh failed: ' + res.reason, 'error');
      return;
    }
    toast(refreshToast(res, force));
    await refresh();
  } catch (exc) {
    console.error(exc);
    toast('Refresh failed: ' + exc.message, 'error');
  } finally {
    refreshing = false;
    menuBtn.disabled = false;
    menuBtn.removeAttribute('aria-busy');
  }
}

// The freshness readout is the anchor of a one-list floating menu (vendored row-menu). The vendored
// component builds the element itself, so its surface id is stamped here, at the call site.
const refreshMenu = createRowMenu().attach('refresh', menuBtn, [
  { label: 'Refresh', glyph: 'refresh-cw', dataset: { track: 'refresh' }, onTap: () => runRefresh(false) },
  { label: 'Force refresh', glyph: 'rotate-cw', dataset: { track: 'refresh-force' }, onTap: () => runRefresh(true) },
]);
refreshMenu.dataset.surface = 'chrome.refresh-menu';

$('cache-clear').addEventListener('click', async () => {
  try {
    const res = await jsonApi('/api/cache/clear', { method: 'POST' });
    if (!res.ok) throw new Error('refused');
    toast('Cache cleared. Rebuilding from the files.');
    await refresh();
  } catch (exc) {
    console.error(exc);
    toast('Could not clear the cache: ' + exc.message, 'error');
  }
});

// ---------------------------------------------------------------------------
// Boot
// ---------------------------------------------------------------------------

// Feature blocks are read before anything that one of them owns starts (the usage log, the billing poll).
// The server decides which blocks are off; a failed read leaves every block on.
const features = initFeatures({
  jsonApi,
  showToast: toast,
  // The data and the billing card follow the switches, so a toggle re-reads them.
  afterToggle: () => { billing.reset(); refresh(); },
});
const billing = initBilling({
  $, jsonApi, setNote, fmtTime, fmtCredits, fmtUsd, isOn: () => features.isOn('billing_card'),
});
features.onChange(syncUsageLog);
initSecuritySettings({ page: document.querySelector('#settings-dialog .settings-page-body'), jsonApi, postAnswer, showToast: toast });
await features.load();
initHealthCheck({ $, jsonApi, showToast: toast }).load();

fetch('/api/version').then((r) => r.json()).then((v) => {
  $('buildReadout').textContent = buildReadoutText(v.git_sha || 'unknown', v.built_at || '');
}).catch(() => {});
initRestartSheet({ fetchJson: jsonApi, postJson: postAnswer });
initStartupUpdate({ fetchJson: jsonApi, postJson: postAnswer });
bindAutoUpdate($('autoUpdateRow'));

const sessionList = initSessions({
  $, state, openSession, fmtCredits, fmtNum, fmtDay, fmtTime,
  onModelChange: () => { filters.paint(); refresh(); },
});
const filters = initFilters({ $, state, periodNames: PERIOD_NAMES, setPeriod, sessions: sessionList });
const nav = initNavTabs({
  storageKey: 'copilot-usage.tab',
  // dynamic-id-exempt: the nav only ever passes one of the four constant data-tab names
  onChange: (tab) => { paintHeader(tab); filters.showFor(tab); usage.trackView(tab); },
});
initSections(document.querySelector('main.app'));
const showSessionName = initSessionName({ jsonApi, showToast: toast, reopen: openSession, refresh });
mountContext($);
initTimeline({ state, jsonApi, setPeriod, renderCharts, showToast: toast });

// A reload or a shared link keeps the period or focus the address names.
const addressPeriod = readDash();
if (addressPeriod) {
  state.period = addressPeriod;
  paintPeriod(addressPeriod);
}
// A link that names a model opens on the list it narrows; a reload keeps the tab you were on.
state.sessionModel = readSessionModel();
if (state.sessionModel) {
  filters.paint();
  const arrival = performance.getEntriesByType('navigation')[0];
  if (arrival && arrival.type === 'navigate') nav.setTab('sessions');
}

// A model in "By model" opens the Sessions list narrowed to it; Back returns to the table.
$('model-table').addEventListener('click', (e) => {
  const button = e.target.closest('button[data-model]');
  if (!button) return;
  if (button.dataset.model !== state.sessionModel) {
    history.replaceState({ tab: 'breakdown' }, '');
    sessionList.setModel(button.dataset.model);
  }
  nav.setTab('sessions');
});

const requests = initRequests({
  jsonApi, fmtCredits, fmtTok, fmtNum, fmtDay, fmtTime, openSession,
  getPeriod: () => state.period,
});

// Back and Forward: restore the model filter, the period or focus, then the explorer sheet, from
// the address.
window.addEventListener('popstate', (e) => {
  const period = readDash() || DEFAULT_PERIOD;
  const model = readSessionModel();
  const modelChanged = model !== state.sessionModel;
  if (modelChanged) {
    state.sessionModel = model;
    state.sessionsExpanded = false;
    filters.paint();
  }
  // The entry a "By model" tap left names its tab; a model coming back shows the list it narrows.
  const tab = (e.state && e.state.tab) || (modelChanged && model ? 'sessions' : '');
  if (tab && tab !== nav.getTab()) nav.setTab(tab);
  if (period !== state.period) {
    if (!period.startsWith('range:')) state.returnPeriod = null;
    setPeriod(period, { fromHistory: true });
  } else if (modelChanged) {
    refresh();
  }
  requests.restoreFromUrl();
});

initInsights({
  jsonApi, fmtTok, fmtNum, fmtDay, fmtTime, openSession,
  openRequests: requests.open,
  getPeriod: () => state.period,
});

initModelSettings({
  $, jsonApi, esc, fmtNum, saveSetting, showToast: toast, colors,
  getSettings: () => settings,
});

// Colour overrides live in the config, so the charts repaint once it arrives.
jsonApi('/api/config').then((cfg) => {
  paintSettings(cfg);
  if (state.summary) render();
}).catch(() => {});

// Armed once the first load has settled, so the first tick is a full interval after it.
refresh().finally(() => startPoll(refreshWhenStale, POLL_MS));
