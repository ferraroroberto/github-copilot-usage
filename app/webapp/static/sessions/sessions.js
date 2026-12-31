/* The Sessions tab's list: its rows, its empty state and the model filter (the filter's own
 * markup too, which it adds to the Filters & sort sheet under the sort).
 *
 * With a model chosen the server (GET /api/sessions?model=) returns only the sessions that used it,
 * ordered by what it billed in each, and every row then shows that model's requests and credits. The
 * choice rides the address (see url-state.js), so it survives a reload and Back/Forward. The rows
 * are drawn from the answer's own model, never the one just picked, so a row is never read under
 * a filter it was not built for.
 */

import { actionRowHtml, esc, splitMeta } from '../shared/rows.js';
import { commitUrl, composeUrl } from '../shared/url-state.js';
import { flagChips } from '../overview/insights.js';
import { contextWords } from '../trends/context-chart.js';

const PREVIEW = 12;

const CONTEXT_KEY = '<p class="footnote">ctx: share of the model’s context window used, peak/average.</p>';

const MODEL_FILTER = `
  <div class="filters-group">
    <div class="row-control-group" data-row-surface="edit">
      <label class="settings-row row-control"><span class="settings-row-label">Model</span>
        <select data-track="filters-model" class="settings-row-select" id="filters-model"><option value="">All models</option></select>
        <svg class="icon settings-row-chevron" aria-hidden="true"><use href="#i-chevron-down"></use></svg>
      </label>
    </div>
  </div>`;

// "9:42 PM–10:03 PM", or one time when the session began and ended in the same minute.
function span(s, fmtTime) {
  const first = fmtTime(s.first_ts);
  const last = fmtTime(s.last_ts);
  return first === last ? first : first + '–' + last;
}

function rowHtml(s, { fmtCredits, fmtNum, fmtDay, fmtTime }) {
  const use = s.model_use;
  const day = fmtDay(s.last_ts);
  const hours = span(s, fmtTime);
  // Most telling words first: a phone width cuts the line from the right.
  const words = use
    ? [fmtNum(use.requests) + ' of ' + fmtNum(s.requests) + ' req', day, contextWords(s), s.project, hours, s.ide]
    : [day, contextWords(s), s.project, hours, fmtNum(s.requests) + ' req', s.ide];
  if (s.estimated_requests) words.push('estimated');
  let figure = fmtCredits(s.credits) + ' cr';
  // A model none of whose requests billed has no spend figure, which is not the same as zero.
  if (use) figure = use.billed_requests ? fmtCredits(use.credits) + ' cr' : 'unbilled';
  return actionRowHtml({
    track: 'session-open',
    data: { sid: s.session_id },
    title: s.title,
    meta: splitMeta(words.join(' · '), figure, flagChips(s.flags)),
  });
}

export function initSessions({ $, state, openSession, fmtCredits, fmtNum, fmtDay, fmtTime, onModelChange }) {
  let optionsHtml = '';
  $('sessions-sort').closest('.filters-group').insertAdjacentHTML('afterend', MODEL_FILTER);
  $('session-list').insertAdjacentHTML('beforebegin', CONTEXT_KEY);

  const answer = () => state.sessions || { model: '', models: [], sessions: [] };

  /** The label of a model key as the last answer lists it; the key itself until one has. */
  function modelLabel(key) {
    const found = (answer().models || []).find((o) => o.value === key);
    return found ? found.label : key;
  }

  function sorted() {
    const rows = [...(answer().sessions || [])];
    if (state.sessionsSort === 'recent') {
      rows.sort((a, b) => (b.last_ts || '').localeCompare(a.last_ts || ''));
    }
    return rows;
  }

  // The options come from the answer; they are redrawn only when they change, so a poll never
  // rebuilds a list that is open.
  function paintOptions() {
    const { model, models = [] } = answer();
    const html = '<option value="">All models</option>' + models.map((o) =>
      `<option value="${esc(o.value)}">${esc(o.label)} (${fmtNum(o.count)})</option>`).join('');
    const select = $('filters-model');
    if (html !== optionsHtml) {
      select.innerHTML = html;
      optionsHtml = html;
    }
    select.value = model;
  }

  function render() {
    const rows = sorted();
    const model = answer().model;
    const name = model ? modelLabel(model) : '';
    $('sessions-count').textContent = rows.length;
    // With no rows the empty state names the model itself.
    $('sessions-model-note').hidden = !(model && rows.length);
    $('sessions-model-note').textContent = model
      ? 'Only sessions that used ' + name + '. Requests and credits are that model’s.' : '';
    $('sessions-empty').hidden = rows.length > 0;
    $('sessions-empty-text').textContent = model
      ? 'No sessions used ' + name + ' in this period.' : 'No sessions in this period.';
    // One way forward at a time: a wider period first, then every model.
    $('sessions-all-models').hidden = !(model && state.period === 'all');
    const shown = state.sessionsExpanded ? rows : rows.slice(0, PREVIEW);
    $('sessions-more').hidden = rows.length <= PREVIEW;
    $('sessions-more').textContent = state.sessionsExpanded ? 'Show fewer' : 'Show all ' + rows.length;
    $('session-list').innerHTML = shown.map((s) => rowHtml(s, { fmtCredits, fmtNum, fmtDay, fmtTime })).join('');
    paintOptions();
  }

  /** Narrow the list to one model key, or to every model with ''; the change is a history entry. */
  function setModel(key) {
    if (key === state.sessionModel) return false;
    state.sessionModel = key;
    state.sessionsExpanded = false;
    commitUrl(composeUrl(state.period, null, key), 'push');
    onModelChange();
    return true;
  }

  $('sessions-more').addEventListener('click', () => {
    state.sessionsExpanded = !state.sessionsExpanded;
    render();
  });
  // The rows are real buttons, so Enter and Space already arrive as a click.
  $('session-list').addEventListener('click', (e) => {
    const button = e.target.closest('button[data-sid]');
    if (button) openSession(button.dataset.sid);
  });
  $('filters-model').addEventListener('change', (e) => setModel(e.target.value));
  $('sessions-all-models').addEventListener('click', () => setModel(''));

  return { render, setModel, modelLabel: () => modelLabel(state.sessionModel) };
}
