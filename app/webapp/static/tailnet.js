/* Settings -> Available features: the opt-in to open the dashboard from other devices on the owner's
 * Tailscale network (GET and PUT /api/tailnet).
 */

import { accessStatus, initAccessRow } from './access-row.js';

const WHAT = 'Open the dashboard from other devices on your Tailscale network.';

export function tailnetStatus(state) {
  return accessStatus(WHAT, 'this machine answers on 127.0.0.1 only.', state);
}

export function initTailnet({ jsonApi, showToast }) {
  return initAccessRow({
    row: 'tailnet', endpoint: '/api/tailnet', status: tailnetStatus, toastName: 'Tailscale access', jsonApi, showToast,
  });
}
