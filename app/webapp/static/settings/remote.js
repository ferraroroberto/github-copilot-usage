/* Settings -> Security: Remote access, the switch that lets a phone open the dashboard by this PC's
 * address over HTTPS (GET and PUT /api/remote).
 *
 * The server owns the state: whether the switch is saved, which bind it resolved at start (src/remote_bind.py),
 * the address to open and the one line that says why it is on this PC only. The bind is made when the server
 * starts, so a switch flipped here says it applies after a restart instead of pretending to be live.
 */

import { initAccessRow } from './access-row.js';

export function remoteStatus(state) {
  const sentence = state.hint || '';
  // The server's sentence describes the bind made at start, which a saved change has made out of date.
  if (state.restart_needed) {
    return { hint: 'Applies after restart', note: 'Restart the server for the saved setting to apply.' };
  }
  if (!state.enabled) return { hint: 'Off', note: sentence || 'Remote access is off: this app opens on this PC only.' };
  if (state.live) return { hint: 'On', note: sentence + (state.url ? ' Open ' + state.url : '') };
  return { hint: 'This PC only', note: sentence };
}

export function initRemote({ jsonApi, showToast }) {
  return initAccessRow({
    row: 'remote', endpoint: '/api/remote', status: remoteStatus, toastName: 'Remote access', jsonApi, showToast,
  });
}
