// F-37, option a, decided by the founder (D-127): nobody joins a team by a
// typed phone number. Whoever may invite makes a link for one role; the person
// opens it with their own account, sees who invites them and for which role,
// and accepts or declines; whoever made the link sees who it was and confirms.
// In a real browser, on a 360-pixel phone, against a running API (8000) and
// web app (3000) filled by scripts/seed_demo.py (DEMO data):
//
//   MARKX_DEMO_TOTP_SECRET=... node e2e/team-invitation.mjs [screenshot-dir]
//
// Without the secret (the staff secret seed_demo.py printed) the staff part is
// skipped, and says so.
//
// 1. The owner of a demo shop makes a link: nowhere to type a number, the one
//    role that can be given is said, the owner gives their own name when their
//    account has none, the link is copied, and no second one is offered while
//    the first holds the last place (English and Amharic).
// 2. Somebody without an account opens it: asked to sign in or make one, and
//    brought back; the link is out of the address at once. They see who
//    invites them, for which role, and what the shop will see of them; they
//    give a name and accept. The shop is still closed to them.
// 3. Another person opens the same link: it does not work any more.
// 4. The owner reads the message that somebody accepted, sees who, and
//    confirms with one tap; a second tap does nothing else. The person opens
//    the shop from the same page.
// 5. The owner takes them off the team and puts them back with one tap, also
//    when the answer to the first tap was lost with the connection.
// 6. A link is declined, after a question; another is cancelled by the owner.
//    A third is accepted and taken back while the owner's page still offers to
//    confirm: the page is read again and says that it has ended. A fourth is
//    accepted by somebody whose account has only an email address nobody has
//    confirmed: the owner is told that MarkX cannot say who that is.
// 7. MarkX's staff: the super administrator (on a computer) makes a link for
//    support; the person sets up their own authenticator and password, by
//    keyboard, and accepts. The answer is lost, and the page still says that
//    they have accepted. Nobody is staff before the confirmation; afterwards
//    the person signs in to the staff area. The account is switched off again.
import { randomInt } from 'node:crypto';
import { createRequire } from 'node:module';

import { accessible, atField, BASE, caller, connection, expect, fits, letters, main, menu, nameTheInviter, nothingElseWentWrong, PHONE, readOut, SHOPS, signIn, tapTwice, teamToken, totp, until, watch } from './phone.mjs';
import { unusedCode } from './staff-code.mjs';
import { BRAND } from './name.mjs';

const { chromium } = createRequire(import.meta.url)('playwright');
const shots = process.argv[2];
const SECRET = process.env.MARKX_DEMO_TOTP_SECRET;
const OWNER = SHOPS['bole-phone-house'];
const NAME = 'Sara Tesfaye (DEMO)';
const PERSON = `0924${randomInt(100000, 1000000)}`;
const OTHER = `0925${randomInt(100000, 1000000)}`;
const button = (part, name) => part.getByRole('button', { name, exact: true });
const shot = (page, name) => (shots ? page.screenshot({ path: `${shots}/team-invitation-${name}.png`, fullPage: true }) : null);
const LINK = 'Make an invitation link';
/** Counts, from now on, how often `words` are put on the page to be read out at once. */
const countAlerts = (page, words) => page.evaluate((said) => {
  window.alertsCounted = 0;
  new MutationObserver((changes) => {
    for (const node of changes.flatMap(({ addedNodes }) => [...addedNodes])) {
      if (node.nodeType !== Node.ELEMENT_NODE) continue;
      window.alertsCounted += [node, ...node.querySelectorAll('[role=alert]')].filter((one) => one.getAttribute('role') === 'alert' && one.textContent.includes(said)).length;
    }
  }).observe(document.body, { childList: true, subtree: true });
}, words);
/** The next call to `path` reaches MarkX, and its answer is lost on the way. */
const loseAnswer = (page, path) => page.route(path, async (route) => {
  connection.drop();
  await route.fetch();
  await route.abort('connectionfailed');
}, { times: 1 });

const browser = await chromium.launch();
let undo = null; // what a journey that fails on the way still puts right
try {
  // 1. The owner makes a link.
  const ownerContext = await browser.newContext(PHONE);
  await ownerContext.grantPermissions(['clipboard-read', 'clipboard-write'], { origin: BASE });
  const owner = await ownerContext.newPage();
  watch(owner, 'owner');
  await owner.goto(`${BASE}/en/sign-in?next=/en/account?show=menu`);
  await signIn(owner, OWNER);
  await owner.waitForURL(menu);
  const asOwner = caller(owner);
  const { seller_id: sellerId, trade_name: shopName } = (await asOwner('GET', '/api/v1/me')).body.sellers[0];
  const team = `${BASE}/en/seller/${sellerId}/team`;
  const own = `/api/v1/seller/${sellerId}`;
  undo = async () => {
    for (const { id } of (await asOwner('GET', `${own}/invitations`)).body?.invitations ?? []) await asOwner('DELETE', `${own}/invitations/${id}`);
    const added = (await asOwner('GET', `${own}/members`)).body?.find((m) => m.phone === `+251${PERSON.slice(1)}`);
    if (added) await asOwner('DELETE', `${own}/members/${added.id}`);
  };
  await owner.goto(team, { waitUntil: 'networkidle' }); // its scripts too, before the first tap
  const inviting = main(owner).locator('[data-invitations]');
  await inviting.getByText('Role: Manager').waitFor();
  expect(await main(owner).locator('input[type=tel], input[name=phone], select').count() === 0, 'the Team page has somewhere to type a number, or offers a role that cannot be given');
  await accessible(owner, 'the team, inviting somebody (en)');
  await nameTheInviter(inviting);
  await tapTwice(owner, button(inviting, LINK));
  const shown = inviting.locator('[data-team-link]');
  await shown.waitFor();
  const link = (await shown.innerText()).trim();
  const token = teamToken(link);
  await inviting.getByText('Nobody has accepted yet.').waitFor();
  await inviting.getByText('Your team has no free place. An open invitation link holds one too.').waitFor();
  expect(await button(inviting, LINK).count() === 0, 'a link is offered though no place is free');
  expect((await asOwner('GET', `${own}/invitations`)).body.invitations.length === 1, 'the second tap made a second link');
  await button(inviting, 'Copy the link').tap();
  await inviting.getByText('Copied.', { exact: true }).waitFor();
  expect(await owner.evaluate(() => navigator.clipboard.readText()) === link, 'what was copied is not the link');
  await accessible(owner, 'the team, a new link shown (en)');
  await shot(owner, 'link-phone-en');
  await owner.goto(team.replace('/en/', '/am/'));
  await main(owner).locator('[data-invitations]').getByText('እስካሁን ማንም አልተቀበለም።').waitFor();
  expect(await main(owner).locator('[data-team-link]').count() === 0, 'a link is shown again later');
  await accessible(owner, 'the team, an open invitation (am)');
  await shot(owner, 'open-phone-am');
  console.log(`1 ${shopName} makes one link for a manager, by a role and never by a number; it is copied, shown once, and holds the last free place`);

  // 2. The invited person, who has no account.
  const personContext = await browser.newContext(PHONE);
  const person = await personContext.newPage();
  watch(person, 'person');
  await person.goto(link);
  await main(person).getByText('To see who it is and for what, sign in to your own account, or create one.', { exact: false }).waitFor();
  await person.waitForFunction(() => location.hash === '');
  await main(person).getByRole('link', { name: 'Create an account' }).waitFor();
  await accessible(person, 'an invitation, before signing in (en)');
  await shot(person, 'sign-in-first-phone-en');
  await main(person).getByRole('link', { name: 'Sign in' }).tap();
  await person.waitForURL(/\/en\/sign-in\?next=/);
  expect(!person.url().includes(token), 'the link is in the address of the sign-in page');
  await signIn(person, PERSON);
  await person.waitForURL(`${BASE}/en/invitation`);
  const invited = main(person).locator('[data-invited-to=seller_member]');
  // Who, and to which team: somebody by name, whoever has made links here before.
  expect(/^\S.* invites you to the team of .+\.$/m.test(await invited.innerText()) && (await invited.innerText()).includes(shopName), `who invites them is not said: ${await invited.innerText()}`);
  await invited.getByText('Your role: Manager').waitFor();
  const told = await invited.innerText();
  expect(told.includes('sees the name you give and your phone number (+251') && told.includes('Until then nothing is added to your account.'), `what the shop will see is not said: ${told}`);
  await accessible(person, 'an invitation to a team (en)');
  await shot(person, 'open-phone-en');
  await person.goto(`${BASE}/am/invitation`);
  await main(person).getByText('ሚናዎ፦ ሥራ አስኪያጅ').waitFor();
  await accessible(person, 'an invitation to a team (am)');
  await shot(person, 'invited-phone-am');
  await letters(person, 2);
  await fits(person, 'an invitation with letters twice as large (am)');
  await letters(person, 1);
  await person.goto(`${BASE}/en/invitation`);
  await button(invited, 'Accept').tap(); // a name is asked for first
  expect(await invited.count() === 1, 'accepted without a name');
  const naming = invited.getByLabel('Your name, so that they know it is you');
  await atField(naming, 'Fill this in.');
  await naming.fill('   '); // spaces are no name
  await button(invited, 'Accept').tap();
  await invited.getByRole('alert').filter({ hasText: 'Enter your name.' }).waitFor();
  await naming.fill(NAME);
  await button(invited, 'Accept').tap();
  await readOut(person, 'You accepted. Now whoever invited you has to confirm.', 'after accepting');
  await accessible(person, 'an invitation that was accepted (en)');
  await shot(person, 'waiting-phone-en');
  const asPerson = caller(person);
  const { status: shut } = await asPerson('GET', own);
  expect(shut === 404 && (await asPerson('GET', '/api/v1/me')).body.sellers.length === 0, `the shop answers ${shut} before the confirmation`);
  console.log('2 somebody without an account opens the link, signs in, comes back, gives a name and accepts; the shop is still closed to them');

  // 3. Another person with the same link.
  const otherContext = await browser.newContext(PHONE);
  const other = await otherContext.newPage();
  watch(other, 'other');
  await other.goto(`${BASE}/en/sign-in?next=/en/account?show=menu`);
  await signIn(other, OTHER);
  await other.waitForURL(menu);
  await other.goto(link);
  await main(other).getByText('This invitation link does not work any more.', { exact: false }).waitFor();
  await accessible(other, 'an invitation that was used by somebody else (en)');
  await otherContext.close();
  console.log('3 the same link, opened by somebody else, does not work any more');

  // 4. The owner is told, sees who, and confirms.
  await owner.goto(`${BASE}/en/account?show=messages`);
  await main(owner).getByText("Someone accepted your invitation to your shop's team.", { exact: false }).first().tap();
  await owner.waitForURL(team);
  const asking = main(owner).locator('[data-invitation-state=accepted]');
  await asking.getByText(`${NAME} accepted. Is this the person you invited?`).waitFor();
  await asking.getByText(`+251${PERSON.slice(1)}`).waitFor();
  await asking.getByText('If you do not know this person, do not confirm', { exact: false }).waitFor();
  await accessible(owner, 'the team, somebody accepted (en)');
  await shot(owner, 'accepted-phone-en');
  await owner.goto(team.replace('/en/', '/am/'));
  await main(owner).locator('[data-invitation-state=accepted]').getByText('ይህን ሰው ካላወቁት አያረጋግጡ', { exact: false }).waitFor();
  await accessible(owner, 'the team, somebody accepted (am)');
  await owner.goto(team);
  await tapTwice(owner, button(asking, 'Yes, confirm'));
  await main(owner).getByRole('status').filter({ hasText: `${NAME} is in the team now.` }).waitFor();
  const row = main(owner).locator('li', { hasText: NAME });
  await button(row, 'Remove from the team').waitFor();
  expect((await asOwner('GET', `${own}/members`)).body.length === 2, 'the second tap did something else');
  await accessible(owner, 'the team, somebody confirmed (en)');
  await person.reload();
  await main(person).getByText(`You are in the team of ${shopName}.`).waitFor();
  await accessible(person, 'an invitation that was confirmed (en)');
  await main(person).getByRole('link', { name: 'Open the shop' }).tap();
  await person.waitForURL(`${BASE}/en/seller/${sellerId}`);
  await main(person).getByRole('heading', { level: 1 }).waitFor();
  expect((await asPerson('GET', own)).status === 200, 'the shop is still closed after the confirmation');
  console.log('4 the owner is told, sees the name and number of whoever accepted, and confirms with one tap; the shop opens for them');

  // 5. Off the team, and back. The answer to the first tap is lost.
  await loseAnswer(owner, `**${own}/members/*`);
  await button(row, 'Remove from the team').tap();
  await button(row, 'Try again').waitFor();
  connection.back();
  await button(row, 'Try again').tap();
  await row.waitFor({ state: 'detached' });
  await main(owner).getByRole('status').filter({ hasText: `${NAME} is no longer in the team.` }).waitFor();
  await button(main(owner), 'Put back').tap();
  await readOut(owner, `${NAME} is in the team again.`, 'after somebody was put back');
  expect((await asPerson('GET', own)).status === 200, 'put back, and still outside');
  await button(row, 'Remove from the team').tap();
  await row.waitFor({ state: 'detached' });
  expect((await asPerson('GET', own)).status === 404, 'off the team, and still inside');
  console.log('5 taken off the team though the answer was lost, put back with one tap, taken off again');

  // 6. Declined, cancelled, taken back, and accepted by nobody knows whom.
  const again = async () => {
    await owner.goto(team, { waitUntil: 'networkidle' });
    await button(inviting, LINK).tap();
    const one = (await inviting.locator('[data-team-link]').innerText()).trim();
    await person.goto('about:blank'); // only what stands after the # would change
    await person.goto(one);
    await invited.waitFor();
  };
  await again();
  await button(invited, 'Decline').tap();
  await main(person).getByText('Decline this invitation? The link then stops working.').waitFor();
  await accessible(person, 'asked before an invitation is declined (en)');
  await button(main(person), 'Yes, decline').tap();
  await readOut(person, 'You declined. Nothing was added to your account.', 'after declining');
  await owner.reload();
  await button(inviting, LINK).waitFor();
  expect(await inviting.locator('[data-invitation-state]').count() === 0, 'a declined invitation is still open');
  await again();
  await button(inviting, 'Cancel this invitation').tap();
  await readOut(owner, 'The invitation has ended.', 'after a cancellation');
  await inviting.locator('[data-team-link]').waitFor({ state: 'detached' }); // it leads nowhere now
  await button(invited, 'Accept').tap();
  await main(person).getByRole('alert').filter({ hasText: 'This invitation link does not work any more.' }).waitFor();
  await until(person, () => document.activeElement?.tagName === 'H1', null, 'the button is gone, and the keyboard is nowhere on the page');
  await again();
  await button(invited, 'Accept').tap();
  await main(person).locator('[data-waiting]').waitFor();
  await owner.reload({ waitUntil: 'networkidle' });
  await button(asking, 'Yes, confirm').waitFor();
  await button(main(person), 'Take my acceptance back').tap();
  await button(main(person), 'Yes, take it back').tap();
  await readOut(person, 'You took your acceptance back. Nothing was added to your account.', 'after taking the acceptance back');
  const late = 'This invitation has ended. Make a new link for the person.';
  await countAlerts(owner, late);
  await button(asking, 'Yes, confirm').tap();
  await asking.waitFor({ state: 'detached' });
  await inviting.getByText(late, { exact: true }).waitFor();
  const times = await owner.evaluate(() => window.alertsCounted);
  expect(times === 1, `"${late}" is read out ${times} times`);
  await inviting.getByText('Free places: 1 of 2.', { exact: false }).waitFor();
  await accessible(owner, 'the team, somebody took their acceptance back (en)');
  const mailContext = await browser.newContext(PHONE);
  const mail = await mailContext.newPage();
  watch(mail, 'mail');
  await mail.goto(`${BASE}/en/register`);
  // The invited person's own name, typed by somebody else.
  const registered = await caller(mail)('POST', '/api/v1/auth/email/register', { name: NAME, email: `team.${randomInt(1e9)}@example.com`, password: 'a long enough password', language: 'en' });
  expect(registered.status === 201, `an account with an email address: ${registered.status}`);
  await button(inviting, LINK).tap();
  const passedOn = teamToken((await inviting.locator('[data-team-link]').innerText()).trim());
  expect((await caller(mail)('POST', '/api/v1/me/team-invitation/accept', { token: passedOn })).status === 200, 'the link was not accepted');
  await mailContext.close();
  await owner.reload();
  await asking.getByText(`${BRAND} cannot say who this is`, { exact: false }).waitFor();
  await accessible(owner, 'the team, somebody accepted who is only a name (en)');
  await shot(owner, 'only-a-name-phone-en');
  await owner.goto(team.replace('/en/', '/am/'));
  await main(owner).locator('[data-unproven]').waitFor();
  await accessible(owner, 'the team, somebody accepted who is only a name (am)');
  await shot(owner, 'only-a-name-phone-am');
  await owner.goto(team, { waitUntil: 'networkidle' });
  await button(asking, 'No, end the invitation').tap();
  await readOut(owner, 'The invitation has ended.', 'after the owner said no');
  console.log('6 a link declined after a question, one cancelled while its page was open, one taken back before the confirmation: none works, and the place is free again; of somebody who is only a name the owner is told so');

  // 7. MarkX's staff.
  if (SECRET) {
    const deskContext = await browser.newContext({ viewport: { width: 1280, height: 900 } });
    const desk = await deskContext.newPage();
    watch(desk, 'staff');
    await desk.goto(`${BASE}/en/admin/sign-in`);
    await desk.fill('input[name=phone]', '0911000900');
    await desk.fill('input[name=password]', process.env.MARKX_DEMO_STAFF_PASSWORD || 'demo-only-staff-password-1');
    // A code already taken in this half minute is refused once (replay protection).
    for (let attempt = 1; ; attempt++) {
      await desk.fill('input[name=totp]', await unusedCode(SECRET));
      await desk.getByRole('button', { name: 'Sign in', exact: true }).click();
      const went = await Promise.race([desk.waitForURL(/\/en\/admin(?!\/sign-in)/).then(() => 'in'), desk.locator('form [role=alert]').waitFor().then(() => 'refused')]);
      if (went === 'in') break;
      expect(attempt < 3, 'the administrator cannot sign in');
      await desk.waitForTimeout(30_000 - (Date.now() % 30_000) + 1_000);
    }
    await desk.goto(`${BASE}/en/admin/staff`, { waitUntil: 'networkidle' });
    const staffing = main(desk).locator('[data-invitations]');
    expect(await main(desk).locator('input[type=tel], input[name=phone], input[name=password]').count() === 0, 'the staff page asks for a number or a password');
    await staffing.getByLabel('Role').selectOption('support');
    await button(staffing, LINK).click();
    const staffLink = (await staffing.locator('[data-team-link]').innerText()).trim();
    await accessible(desk, 'the staff page, a new link shown (en)');
    await shot(desk, 'staff-link-desktop-en');
    await person.goto(staffLink);
    const joining = main(person).locator('[data-invited-to=staff]');
    await joining.getByText(`${BRAND}'s staff`, { exact: false }).first().waitFor();
    await joining.getByText('Your role: Support').waitFor();
    await accessible(person, `an invitation to ${BRAND}'s staff (en)`);
    await shot(person, 'staff-phone-en');
    // Half an hour after signing in MarkX wants a fresh one. Nobody waits here
    // that long: its two answers are played. The page says what to do now, to
    // whoever listens too.
    await person.route('**/api/v1/me/team-invitation/staff-setup', (route) => route.fulfill({ status: 409, json: { error: { code: 'staff_sign_in_again', message_key: 'errors.staff_sign_in_again', message: 'Sign in again.' } } }), { times: 1 });
    await person.route('**/api/v1/me/team-invitation/view', async (route) => {
      const response = await route.fetch();
      await route.fulfill({ response, json: { ...(await response.json()), cannot_accept: 'staff_sign_in_again' } });
    }, { times: 1 });
    await button(joining, 'Set up my authenticator app').tap();
    await readOut(person, 'You signed in a while ago.', 'when the last sign-in is too long ago');
    await accessible(person, `an invitation to ${BRAND}'s staff, too long after signing in (en)`);
    await person.reload({ waitUntil: 'networkidle' });
    await joining.waitFor();
    // By keyboard: the reader is taken to the secret, not to "Decline".
    await button(joining, 'Set up my authenticator app').focus();
    await person.keyboard.press('Enter');
    await joining.locator('[data-staff-setup]').waitFor();
    await person.waitForFunction(() => document.activeElement?.textContent === 'Your authenticator secret — shown once', null, { timeout: 5_000 }).catch(async () => {
      throw new Error(`after setting up the authenticator the keyboard is on "${await person.evaluate(() => document.activeElement?.textContent?.slice(0, 60))}"`);
    });
    const secret = (await joining.locator('[data-staff-setup] code').innerText()).trim();
    expect(/^[A-Z2-7]{32}$/.test(secret), `the authenticator secret: ${secret}`);
    expect((await joining.getByRole('link', { name: 'Open in my authenticator app' }).getAttribute('href')).startsWith('otpauth://totp/'), 'no link for the authenticator app');
    await accessible(person, 'setting up a staff sign-in (en)');
    await shot(person, 'staff-setup-phone-en');
    const password = 'demo-only-support-password-1';
    await joining.getByLabel('Your staff password (at least 12 characters)').fill(password);
    await joining.getByLabel('The code the app shows now').fill('000000');
    await button(joining, 'Accept').tap();
    await joining.getByText('That code is not right.', { exact: false }).waitFor();
    await joining.getByLabel('The code the app shows now').fill(totp(secret));
    await loseAnswer(person, '**/api/v1/me/team-invitation/accept');
    await button(joining, 'Accept').tap();
    await joining.getByRole('alert').waitFor();
    connection.back();
    // Whatever they try next leads to what has happened.
    await button(joining, 'Set it up again').tap();
    await main(person).locator('[data-waiting]').waitFor();
    await readOut(person, 'You accepted. Now whoever invited you has to confirm.', 'after an acceptance whose answer was lost');
    expect(await main(person).getByRole('alert').count() === 0, 'the old problem stands beside the good news');
    await accessible(person, 'a staff invitation accepted, its answer lost (en)');
    const early = await asPerson('POST', '/api/v1/auth/staff/sign-in', { phone: PERSON, password, totp_code: totp(secret, 1) });
    expect(early.status === 401, `a member of staff before the confirmation: ${early.status}`);
    await desk.reload();
    const asked = staffing.locator('[data-invitation-state=accepted]');
    await asked.getByText(`${NAME} accepted.`, { exact: false }).waitFor();
    const said = await asked.innerText();
    expect(said.includes(`…${PERSON.slice(-4)}`) && !said.includes(PERSON.slice(1)) && !(await desk.content()).includes(secret), `the administrator sees more or less than they should: ${said}`);
    await accessible(desk, 'the staff page, somebody accepted (en)');
    await shot(desk, 'staff-accepted-desktop-en');
    await button(asked, 'Yes, confirm').click();
    await readOut(desk, `${NAME} is a member of staff now.`, 'after a member of staff was confirmed');
    const newcomer = await (await browser.newContext({ viewport: { width: 1280, height: 900 } })).newPage();
    watch(newcomer, 'newcomer');
    await newcomer.goto(`${BASE}/en/admin/sign-in`);
    await newcomer.fill('input[name=phone]', PERSON);
    await newcomer.fill('input[name=password]', password);
    await newcomer.fill('input[name=totp]', totp(secret, 1));
    await newcomer.getByRole('button', { name: 'Sign in', exact: true }).click();
    await newcomer.waitForURL(/\/en\/admin(?!\/sign-in)/);
    await newcomer.getByText('Role: Support').first().waitFor();
    const asDesk = caller(desk);
    const account = (await asDesk('GET', '/api/v1/admin/staff')).body.find((one) => one.name === NAME && one.phone_last4 === PERSON.slice(-4));
    expect((await asDesk('POST', `/api/v1/admin/staff/${account.id}/active`, { active: false, reason: 'Only a trial (DEMO).' })).status === 200, 'the demo account is not switched off');
    console.log(`7 ${BRAND}'s staff: a link for support; the person chooses their own password and authenticator; staff only after the administrator confirmed, who saw a name and four digits; switched off again`);
  } else {
    console.log("7 skipped: set MARKX_DEMO_TOTP_SECRET for the staff part");
  }

  // The refusals the steps ask for: the shop before the confirmation and off
  // the team is "not found" (not noted); a link that ended (404, not noted);
  // a confirmation that came too late (409); a name of spaces and a wrong
  // authenticator code (422); a sign-in too long ago (409, played); the
  // sign-in of somebody who is not staff yet, and a code of the
  // administrator's taken twice (401).
  nothingElseWentWrong([['owner', 409], ['person', 422], ['person', 422], ['person', 409], ['person', 401], ['staff', 401], ['staff', 401]]);
  console.log('invitations to a team: all steps passed');
} finally {
  if (undo) await undo().catch(() => {});
  await browser.close();
}
