/* Settings -> Available features: the opt-in to open the dashboard from other devices on the same local
 * network, over plain HTTP on this machine's private address (GET and PUT /api/lan).
 */

import { accessStatus, initAccessRow } from './access-row.js';

const WHAT = 'Open the dashboard from other devices on your local network, over plain HTTP.';

export function lanStatus(state) {
  return accessStatus(WHAT, 'this machine answers on 127.0.0.1 only.', state);
}

export function initLan({ jsonApi, showToast }) {
  return initAccessRow({
    row: 'lan', endpoint: '/api/lan', status: lanStatus, toastName: 'Local network access', jsonApi, showToast,
  });
}
