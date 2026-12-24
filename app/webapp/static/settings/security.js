/* Settings > Security: the app password, remote access and the billing token, in one group.
 *
 * The Password row and its sheet are the vendored security-settings' (GET and POST /api/security/password),
 * with a needed restart handed to the page foot's restart sheet. The group's markup is here, beside what
 * fills it; app.js paints the billing token from the config it reads for the whole page.
 */

import { openRestartSheet } from '../_vendored/shell/page-foot/restart-sheet.js';
import { bindSecuritySettings } from '../_vendored/access/security-settings/security-settings.js';
import { initRemote } from './remote.js';

const GROUP = `
  <h3 class="settings-group-label" id="settingsGroupSecurity">Security</h3>
  <section class="card settings-group" aria-labelledby="settingsGroupSecurity" data-surface="shared.security">
    <button type="button" class="settings-row" id="securityPasswordRow" aria-haspopup="dialog" data-track="security.password">
      <svg class="icon settings-row-icon" aria-hidden="true"><use href="#i-lock"></use></svg>
      <span class="settings-row-label">Password</span>
      <span class="settings-row-value" data-security-password-state></span>
      <svg class="icon settings-row-chevron" aria-hidden="true"><use href="#i-chevron-right"></use></svg>
    </button>
    <label class="settings-row" data-remote-row>
      <svg class="icon settings-row-icon" aria-hidden="true"><use href="#i-globe"></use></svg>
      <span class="settings-row-text"><span class="settings-row-label" title="Open from my phone and other devices">Remote access</span><span class="settings-row-hint" id="remote-hint">On</span></span>
      <button data-track="feature-remote" id="remote-switch" class="toggle on" type="button" role="switch" aria-checked="true" aria-label="Open from my phone and other devices"><span class="knob"></span><span class="toggle-label">ON</span></button>
    </label>
    <div class="settings-row" data-feature-ui="billing_card">
      <svg class="icon settings-row-icon" aria-hidden="true"><use href="#i-lock"></use></svg>
      <span class="settings-row-label">Billing token</span>
      <span class="settings-row-value" id="set-pat-value">Not set</span>
    </div>
  </section>
  <p class="settings-footnote" id="remote-note"></p>
  <p class="settings-footnote" id="set-pat-note" data-feature-ui="billing_card" hidden></p>`;

// Adds the group at the end of the Settings page and wires its rows. Runs before the feature blocks are
// read, so a block that is off hides its row here too.
export function initSecuritySettings({ page, jsonApi, postAnswer, showToast }) {
  page.insertAdjacentHTML('beforeend', GROUP);
  const remote = initRemote({ jsonApi, showToast });
  remote.load();
  bindSecuritySettings(document.getElementById('securityPasswordRow'), {
    fetchJson: jsonApi,
    // A first password changes what the Remote access row under it says, so that row is read again.
    postJson: async (url, body) => {
      const answer = await postAnswer(url, body);
      if (answer.status === 200) remote.load();
      return answer;
    },
    restart: openRestartSheet,
  });
}
