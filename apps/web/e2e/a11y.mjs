// The automatic accessibility check of the browser journeys (D-100): axe-core
// (a development dependency, pinned in package-lock.json) runs in the page
// against the WCAG 2.1 A and AA rules. Any violation fails the journey, with
// the rule, how serious it is and the element, so it can be fixed.
//
//   import { checkAccessibility } from './a11y.mjs';
//   await checkAccessibility(page, 'cart (en)');
import { createRequire } from 'node:module';

const AXE = createRequire(import.meta.url).resolve('axe-core/axe.min.js');
const RULES = ['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa'];

// Next.js makes the title anew each time a page is read again, as after every
// action, and for a third of a second there may be none: a check that looked
// just then failed by chance ("document-title"). The check waits for the
// title, ten seconds at most in all, and then looks whatever it found (D-126).
const LONGEST_WAIT = 10_000;
const titleIsThere = (page, timeout) => page.waitForFunction(() => document.title !== '', null, { timeout }).catch(() => {});

async function look(page) {
  // The site's CSP allows inline scripts (D-084), so axe can be added as one.
  if (!(await page.evaluate(() => 'axe' in window))) await page.addScriptTag({ path: AXE });
  return (await page.evaluate((tags) => window.axe.run(document, { runOnly: { type: 'tag', values: tags } }), RULES)).violations;
}

export async function checkAccessibility(page, label) {
  const began = Date.now();
  await titleIsThere(page, LONGEST_WAIT);
  let violations = await look(page);
  const title = (v) => v.id === 'document-title';
  if (violations.some(title)) {
    // The title may have gone in the tenth of a second between the wait and
    // axe's look. Wait for it, in what is left of the ten seconds, and look
    // once more: only the title is judged by the second look, so whatever else
    // the first one found stays, and a page whose title is missing for good
    // still fails, in axe's own words. (Never 0: that would wait for ever.)
    await titleIsThere(page, Math.max(1, LONGEST_WAIT - (Date.now() - began)));
    violations = [...violations.filter((v) => !title(v)), ...(await look(page)).filter(title)];
  }
  if (violations.length) {
    const found = violations.map((v) => `${v.id} [${v.impact}] x${v.nodes.length}: ${v.help} (${v.nodes[0].target.join(' ')})`);
    throw new Error(`accessibility, ${label}:\n  ${found.join('\n  ')}`);
  }
  console.log(`  accessibility (axe, WCAG 2.1 A and AA): ${label}: no violations`);
}
