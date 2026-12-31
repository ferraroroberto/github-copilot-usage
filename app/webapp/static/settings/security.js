/* Settings > Security: the app password and remote access, in one group.
 *
 * The Password row and its sheet are the vendored security-settings' (GET and POST /api/security/password),
 * with a needed restart handed to the page foot's restart sheet. The group's markup is here, beside what
 * fills it.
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
  </section>
  <p class="settings-footnote" id="remote-note"></p>`;

// Adds the group ahead of the page's Info group, which stays last, and wires its rows. Runs before the feature blocks are
// read, so a block that is off hides its row here too.
export function initSecuritySettings({ page, jsonApi, postAnswer, showToast }) {
  page.querySelector('#group-info').insertAdjacentHTML('beforebegin', GROUP);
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
