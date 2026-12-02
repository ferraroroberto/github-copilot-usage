/* Settings -> Available features: one opt-in switch for a way of opening the dashboard from other devices.
 *
 * The server (GET and PUT on the row's endpoint) owns the state: whether the option is saved, whether this
 * server is serving it right now, the address to open, and why it is not. The bind is made when the server
 * starts, so a switch flipped here says it applies after a restart instead of pretending to be live.
 */

import { setSwitch } from './_vendored/switch/switch.js';

const $ = (id) => document.getElementById(id);

// The row's hint is one truncated line on a phone, so it only says the state; the footnote wraps and
// carries the sentence and the address.
export function accessStatus(what, off, state) {
  if (!state.enabled) {
    return state.live
      ? { hint: 'Off after restart', note: what + ' Off after the next restart.' }
      : { hint: 'Off', note: what + ' Off: ' + off };
  }
  if (state.live) return { hint: 'On', note: what + ' Open ' + state.url };
  if (state.restart_needed) return { hint: 'On after restart', note: what + ' Takes effect when the server restarts.' };
  return {
    hint: 'Unavailable here',
    note: what + ' Not available, staying on 127.0.0.1: ' + (state.reason || 'no reason was reported') + '.',
  };
}

// `row` names the element ids (`<row>-switch`, `-hint`, `-note`); `toastName` is the row's name in the toast.
export function initAccessRow({ row, endpoint, status, toastName, jsonApi, showToast }) {
  const btn = $(row + '-switch');
  let current = null;

  function paint(state) {
    current = state;
    const { hint, note } = status(state);
    setSwitch(btn, state.enabled);
    $(row + '-hint').textContent = hint;
    $(row + '-note').textContent = note;
  }

  async function load() {
    try {
      paint(await jsonApi(endpoint));
    } catch (exc) {
      // Without the state the row keeps its off look, which is what the server does by default.
      console.error(exc);
    }
  }

  btn.addEventListener('click', async () => {
    if (!current) return;
    const next = !current.enabled;
    setSwitch(btn, next);
    try {
      paint(await jsonApi(endpoint, {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ enabled: next }),
      }));
      showToast(toastName + (next ? ' on after the next restart' : ' off after the next restart'));
    } catch (exc) {
      console.error(exc);
      setSwitch(btn, current.enabled);
      showToast('Could not save that setting. Try again.', 'error');
    }
  });

  return { load };
}
