/* Sign-in on a 401: any /api call a signed-out device makes waits on the vendored sign-in sheet, then repeats.
 *
 * The server answers 401 only to a caller that is not this PC and has no session (the PC itself is never
 * asked). A successful POST /api/login sets the session cookie, so every later call, a link or a beacon
 * included, carries it with no token kept in the page.
 */

import { requestSignIn } from '../_vendored/access/sign-in/sign-in.js';

const LOGIN = '/api/login';
const HINT = 'Enter the app password to open this dashboard.';

function isApiCall(input) {
  const url = new URL(input instanceof Request ? input.url : String(input), location.href);
  return url.origin === location.origin && url.pathname.startsWith('/api/') && url.pathname !== LOGIN;
}

export function installSignInGate() {
  const send = window.fetch.bind(window);
  window.fetch = async (input, init) => {
    // A Request's body is read once, so the repeat needs its own copy.
    const again = input instanceof Request ? input.clone() : input;
    const res = await send(input, init);
    if (res.status !== 401 || !isApiCall(input)) return res;
    await requestSignIn({ endpoint: LOGIN, hint: HINT, onToken: () => {} });
    return send(again, init);
  };
}
