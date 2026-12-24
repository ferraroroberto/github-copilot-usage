/* Settings > Data structure: how the app's own databases are built.
 *
 * The rows and the sheet are the vendored data-structure's (GET /api/schema: structure only, never a row
 * of data). Read when Settings opens, never polled. The group's markup is here, beside what fills it.
 */

import { initDataStructure } from '../_vendored/data/data-structure/data-structure.js';

// The clipboard API needs a secure context and may refuse. The fallback copies a selected textarea that
// sits inside the open sheet: the page behind a modal is inert, so a textarea out there copies nothing.
async function copyText(text) {
  let failure = null;
  if (navigator.clipboard && navigator.clipboard.writeText) {
    try {
      await navigator.clipboard.writeText(text);
      return;
    } catch (exc) {
      failure = exc;
    }
  }
  if (!copyWithSelection(text)) throw failure || new Error('the browser blocked the clipboard');
}

function copyWithSelection(text) {
  const host = document.querySelector('.data-structure-sheet[open]') || document.body;
  const area = document.createElement('textarea');
  area.value = text;
  area.setAttribute('readonly', '');
  area.setAttribute('aria-hidden', 'true');
  area.style.cssText = 'position:fixed;top:0;left:0;width:1px;height:1px;opacity:0;';
  const previous = document.activeElement;
  host.appendChild(area);
  try {
    area.focus();
    area.select();
    area.setSelectionRange(0, text.length);
    return document.execCommand('copy');
  } catch {
    return false;
  } finally {
    area.remove();
    if (previous && previous.focus) previous.focus();
  }
}

// The heading, the card the vendored rows fill and the footnote.
const GROUP = `
  <h3 class="settings-group-label" id="group-structure">Data structure</h3>
  <section class="card settings-group" data-surface="settings.data-structure" id="dataStructure" aria-labelledby="group-structure"></section>
  <p class="settings-footnote">The tables and links of this app's own databases, read when Settings opens. Structure only, never a row of data.</p>`;

// Adds the group to the Settings page, ahead of the `next` element.
export function initDataStructureSettings(next) {
  next.insertAdjacentHTML('beforebegin', GROUP);
  return initDataStructure(document.getElementById('dataStructure'), { copyText });
}
