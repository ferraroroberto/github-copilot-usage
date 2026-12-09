/* Settings -> Available features: a switch whose state the server owns (GET and PUT on the row's endpoint).
 * The bind is made when the server starts, so a switch flipped here says it applies after a restart instead
 * of pretending to be live. `status(state)` turns the server's answer into the row's hint and footnote.
 */

import { setSwitch } from './_vendored/switch/switch.js';

const $ = (id) => document.getElementById(id);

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
