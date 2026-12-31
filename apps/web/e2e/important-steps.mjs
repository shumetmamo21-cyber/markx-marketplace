// Important steps ask once more who does them (D-190), against a running API (8000) and web app (3000)
// filled by scripts/seed_demo.py (DEMO data), on a phone of 360 pixels:
//
//   node e2e/important-steps.mjs [screenshot-folder]
//
// 1. A shop's owner whose account has no password signed in a while ago and invites somebody: the page
//    says why it asks and offers a new sign-in, which leads back to the same place with what was typed.
//    Then the invitation goes through, and the next step asks for nothing.
// 2. An owner with a password is asked for it in the same form; a wrong one says so and keeps everything;
//    after the right one a link, another link and a member put back ask only once. Taking somebody off asks
//    for nothing. The owner reads what somebody else of the team did.
// 3. Closing a shop asks too, in its own place.
// 4. A super administrator changes a setting: the staff password in the same form, what was typed stays,
//    and the next steps (a role, somebody switched on again) ask for nothing. Switching off never asks.
//    The other super administrator reads who did what; whoever did it reads nothing.
//
// English and Amharic, axe, 320 pixels, letters twice as large. What it changes it puts back at its end.
import { spawnSync } from 'node:child_process';
import { randomInt } from 'node:crypto';
import { createRequire } from 'node:module';

import { accessible, BASE, caller, expect, fits, letters, main, nothingElseWentWrong, PHONE, SHOPS, signIn, teamToken, totp, until, watch } from './phone.mjs';
import { messages } from './name.mjs';

const { chromium } = createRequire(import.meta.url)('playwright');
const [shots] = process.argv.slice(2);
const LANGS = ['am', 'en'];
const words = Object.fromEntries(LANGS.map((lang) => [lang, messages(lang)]));
const RUN = `${randomInt(1e5, 1e6)}`;
const OWNER = SHOPS['piassa-electronics'];
const PASSWORD = `journey important ${RUN}`;
const EMAIL = `important.${RUN}@example.com`;
const STAFF_PASSWORD = 'demo-only-important-password';
const [BOSS, OTHER, HELPER] = ['0917', '0918', '0919'].map((start) => `${start}${RUN}`);
const PERSON = `0926${RUN}`;
const button = (part, name) => part.getByRole('button', { name, exact: true });
const said = (text, values) => Object.entries(values).reduce((all, [name, value]) => all.replaceAll(`{${name}}`, value), text);

function python(script, ...args) {
  const done = spawnSync('uv', ['run', 'python', '-c', `import sys
from datetime import UTC, datetime, timedelta
from sqlalchemy import select, text, update
from markx.accounts import service
from markx.accounts.models import Session, StaffMember, StaffRole, User
from markx.core import settings_store
from markx.core.db import session_scope
with session_scope() as db:
${script.trim().split('\n').map((line) => `    ${line}`).join('\n')}`, ...args], { cwd: new URL('../../api/', import.meta.url), encoding: 'utf8' });
  expect(done.status === 0, `the demo data: ${done.stderr.slice(-700)}`);
  return done.stdout.trim();
}
const e164 = (phone) => `+251${phone.slice(1)}`;
/** Twenty minutes go by for this person: their sign-in, and the last answer, are no longer recent. */
const later = (phone) => python(`
ago = datetime.now(UTC) - timedelta(minutes=20)
who = select(User.id).where(User.phone == sys.argv[1]).scalar_subquery()
db.execute(update(Session).where(Session.user_id == who).values(created_at=ago, proved_at=None))`, e164(phone));

const browser = await chromium.launch();
const undo = [];
try {
  const open = async (who) => {
    const page = await (await browser.newContext({ ...PHONE, ...(shots ? { deviceScaleFactor: 2 } : {}) })).newPage();
    watch(page, who);
    return page;
  };
  const checked = async (page, label) => {
    await accessible(page, label);
    await page.setViewportSize({ width: 320, height: 640 });
    await fits(page, `${label}, 320 pixels`);
    await page.setViewportSize(PHONE.viewport);
    await letters(page, 2);
    await fits(page, `${label}, letters twice as large`);
    await letters(page, 1);
  };
  /** The place where it asks, in the middle of a phone's and of a computer's screen. */
  const shot = async (page, part, name, lang) => {
    if (!shots) return;
    for (const [device, size] of [['desktop', { width: 1280, height: 900 }], ['phone', PHONE.viewport]]) {
      await page.setViewportSize(size);
      await page.waitForTimeout(1_100);
      await part.first().evaluate((one) => one.scrollIntoView({ block: 'center' }));
      await page.screenshot({ path: `${shots}/important-steps-${name}-${device}-${lang}.png` });
    }
    await page.setViewportSize(PHONE.viewport);
  };
  const done = async (answer, what) => {
    const { status, body } = await answer;
    expect(status >= 200 && status < 300, `${what}: ${status} ${JSON.stringify(body)}`);
    return body;
  };
  /** Whoever goes by keyboard or by ear stands in the field for the password. */
  const inTheField = (page, label) => until(page, () => document.activeElement?.getAttribute('type') === 'password', null, `${label}: the keyboard is not in the field`);
  const asks = (part) => part.locator('[data-ask-again]');

  // 1. No password: a new sign-in, and back.
  const owner = await open('the owner');
  await owner.goto(`${BASE}/en/sign-in?next=/en/cart`, { waitUntil: 'networkidle' });
  await signIn(owner, OWNER);
  await owner.waitForURL(`${BASE}/en/cart`);
  const asOwner = caller(owner);
  const { seller_id: seller } = (await asOwner('GET', '/api/v1/me')).body.sellers[0];
  const own = `/api/v1/seller/${seller}`;
  const seats = python("print(settings_store.get_int(db, 'sellers.starter_seats'))\nsettings_store.set_setting(db, 'sellers.starter_seats', 9)\nprint(db.scalar(select(User.name).where(User.phone == sys.argv[1])) or '')\ndb.execute(update(User).where(User.phone == sys.argv[1]).values(name=None))", e164(OWNER)).split('\n');
  undo.push(() => python(`
settings_store.set_setting(db, 'sellers.starter_seats', int(sys.argv[2]))
who = select(User.id).where(User.phone == sys.argv[1]).scalar_subquery()
seller = sys.argv[4]
db.execute(text("update team_invitations set status = 'cancelled', finished_at = now() where seller_id = :s and status in ('pending', 'accepted')"), {"s": seller})
db.execute(text("update seller_members set is_active = false where seller_id = :s and role <> 'owner'"), {"s": seller})
db.execute(update(User).where(User.phone == sys.argv[1]).values(name=sys.argv[3] or None, email=None, email_confirmed_at=None, password_hash=None, password_changed_at=None))`, e164(OWNER), seats[0], seats[1] ?? '', seller));
  const inviting = (page) => main(page).locator('[data-invitations]');
  for (const lang of LANGS) {
    const t = words[lang], a = t.askAgain;
    later(OWNER);
    await owner.goto(`${BASE}/${lang}/seller/${seller}/team`, { waitUntil: 'networkidle' });
    // The account has a name after the first time: only without one is it asked for.
    const name = inviting(owner).locator('input[name=name]');
    if (lang === LANGS[0]) await name.fill('Almaz Kebede (DEMO)');
    await button(inviting(owner), t.invite.make).tap();
    const asked = asks(inviting(owner));
    await asked.getByText(`${a.team} ${a.signInLead}`, { exact: true }).waitFor();
    await until(owner, () => document.activeElement?.closest('[data-ask-again]') !== null, null, 'nobody who listens is told why it asks');
    expect((await asOwner('GET', `${own}/invitations`)).body.invitations.length === (lang === LANGS[0] ? 0 : 1), 'a link was made before it was known who asks');
    await checked(owner, `a new sign-in is asked for (${lang})`);
    await shot(owner, asked, 'sign-in-again', lang);
    await button(asked, a.signInAgain).tap();
    await owner.waitForURL(new RegExp(`/${lang}/sign-in\\?next=`));
    // The words of the sign-in page are the reader's; the way through it is the same.
    await owner.goto(owner.url().replace(`/${lang}/sign-in`, '/en/sign-in'), { waitUntil: 'networkidle' });
    await signIn(owner, OWNER);
    await owner.waitForURL(`${BASE}/${lang}/seller/${seller}/team#invite-title`);
    if (lang === LANGS[0]) {
      await name.waitFor();
      await until(owner, () => document.querySelector('input[name=name]')?.value === 'Almaz Kebede (DEMO)', null, 'what was typed is gone');
    }
    expect(await asks(main(owner)).count() === 0, 'it asks before anything was pressed');
    await button(inviting(owner), t.invite.make).tap();
    await inviting(owner).locator('[data-team-link]').waitFor();
    expect(!(await owner.evaluate(() => JSON.stringify({ ...sessionStorage }))).includes('Almaz'), 'what was typed stays on the phone');
  }
  console.log('1 without a password: a new sign-in, back to the same place with what was typed, and then nothing is asked');

  // 2. With a password, in the same form.
  await done(asOwner('POST', '/api/v1/me/email', { email: EMAIL, password: PASSWORD }), 'an address and a password');
  const helper = await open('the helper');
  await helper.goto(`${BASE}/en/sign-in?next=/en/cart`, { waitUntil: 'networkidle' });
  await signIn(helper, PERSON);
  await helper.waitForURL(`${BASE}/en/cart`);
  const asHelper = caller(helper);
  let refusals = 0;
  for (const lang of LANGS) {
    const t = words[lang], a = t.askAgain;
    later(OWNER);
    await owner.goto(`${BASE}/${lang}/seller/${seller}/team`, { waitUntil: 'networkidle' });
    await button(inviting(owner), t.invite.make).tap();
    const asked = asks(inviting(owner));
    await asked.getByText(`${a.team} ${a.holds}`, { exact: true }).waitFor();
    await inTheField(owner, `inviting (${lang})`);
    await checked(owner, `the password is asked for (${lang})`);
    await shot(owner, asked, 'password', lang);
    await asked.getByLabel(a.password).fill('not my password');
    await owner.waitForTimeout(1_100);
    await button(inviting(owner), t.invite.make).tap();
    await inviting(owner).getByRole('alert').filter({ hasText: t.apiErrors.current_password_wrong }).waitFor();
    refusals += 1;
    await shot(owner, asked, 'wrong-password', lang);
    await asked.getByLabel(a.password).fill(PASSWORD);
    await button(inviting(owner), t.invite.make).tap();
    const link = inviting(owner).locator('[data-team-link]');
    await link.waitFor();
    expect(await asks(main(owner)).count() === 0, 'it still asks');
    if (lang === LANGS[0]) {
      // The next steps ask for nothing.
      const accepted = await asHelper('POST', '/api/v1/me/team-invitation/accept', { token: teamToken((await link.innerText()).trim()), name: 'Tesfa Alemu (DEMO)' });
      expect(accepted.status === 200, `accepting: ${accepted.status}`);
      await owner.reload({ waitUntil: 'networkidle' });
      await button(inviting(owner), t.invite.confirm).tap();
      await main(owner).getByText(said(t.invite.inTeam, { who: 'Tesfa Alemu (DEMO)' })).waitFor();
    }
    // Taking somebody off asks for nothing, however long ago the sign-in was; putting them back does.
    later(OWNER);
    await owner.waitForTimeout(1_100);
    await button(main(owner), t.seller.memberRemove).tap();
    const changed = main(owner).locator('[data-team-changed]');
    await changed.waitFor();
    await owner.waitForTimeout(1_100);
    await button(changed, t.seller.memberBack).tap();
    await inTheField(owner, 'putting somebody back');
    await checked(owner, `putting somebody back (${lang})`);
    await shot(owner, changed, 'put-back', lang);
    await asks(changed).getByLabel(a.password).fill(PASSWORD);
    await button(asks(changed), a.go).tap();
    await changed.getByText(said(t.seller.memberIsBack, { name: 'Tesfa Alemu (DEMO)' })).waitFor();
  }
  // Somebody else of the team makes a link, and the owner reads of it.
  await done(asHelper('POST', `${own}/invitations?lang=en`, { role: 'manager' }), 'a link of the manager');
  for (const lang of LANGS) {
    const n = words[lang].notifications;
    await owner.goto(`${BASE}/${lang}/account?show=messages`, { waitUntil: 'networkidle' });
    const shop = (await asOwner('GET', '/api/v1/me')).body.sellers[0].trade_name;
    const line = main(owner).getByText(said(n.seller_team_invited, { who: 'Tesfa Alemu (DEMO)', shop, role: words[lang].labels.sellerRole.manager })).first();
    await line.waitFor();
    await accessible(owner, `the owner's messages (${lang})`);
    await shot(owner, line, 'owner-is-told', lang);
  }
  expect(!(await main(owner).innerText()).includes('Almaz Kebede (DEMO) made'), 'the owner is told of the own step');
  console.log('2 with a password: asked in the same form, once for several steps; taking off asks for nothing; the owner hears of others');

  // 3. Closing a shop: an application of somebody new, who withdraws it.
  const closing = await open('who closes');
  await closing.goto(`${BASE}/en/register`);
  const asClosing = caller(closing);
  await done(asClosing('POST', '/api/v1/auth/email/register', { name: 'Hanna (DEMO)', email: `closing.${RUN}@example.com`, password: PASSWORD, language: 'en' }), 'an account');
  const invited = python("print(settings_store.get_bool(db, 'sellers.invite_only'))");
  expect(invited === 'False', 'this server takes applications of invited people only');
  const applied = await done(asClosing('POST', '/api/v1/seller/applications', { kind: 'business', legal_name: `Closing ${RUN} PLC (DEMO)`, trade_name: `Closing ${RUN} (DEMO)`, tin: `7${RUN}${RUN.slice(0, 3)}`, licence_number: 'AA/14/2/000123/2018', contact_phone: '0911223344', shop_address: 'Merkato, demo street 4' }), 'an application');
  const agoByEmail = () => python(`
who = select(User.id).where(User.email == sys.argv[1]).scalar_subquery()
db.execute(update(Session).where(Session.user_id == who).values(created_at=datetime.now(UTC) - timedelta(minutes=20), proved_at=None))`, `closing.${RUN}@example.com`);
  for (const lang of LANGS) {
    const t = words[lang], a = t.askAgain;
    agoByEmail();
    // As after a new sign-in, which leads back here: the fold is open.
    await closing.goto('about:blank');
    await closing.goto(`${BASE}/${lang}/seller/${applied.id}#close`, { waitUntil: 'networkidle' });
    const fold = main(closing).locator('details#close');
    await fold.locator('input[name=confirm]').check();
    await button(fold, t.seller.closeSend).tap();
    await asks(fold).getByText(`${a.close} ${a.holds}`, { exact: true }).waitFor();
    await inTheField(closing, `closing (${lang})`);
    expect(await fold.locator('input[name=confirm]').isChecked(), 'what was ticked is gone');
    await checked(closing, `closing asks (${lang})`);
    await shot(closing, asks(fold), 'close', lang);
    if (lang !== LANGS.at(-1)) continue;
    await asks(fold).getByLabel(a.password).fill(PASSWORD);
    await button(fold, t.seller.closeSend).tap();
    await closing.waitForURL(`${BASE}/${lang}`);
    // It says that it is done (D-191).
    await main(closing).getByRole('status').filter({ hasText: t.seller.closedNow.slice(t.seller.closedNow.indexOf('}') + 1, t.seller.closedNow.indexOf('}') + 12) }).waitFor();
  }
  expect((await asClosing('GET', '/api/v1/me')).body.sellers.every((one) => one.status === 'closed'), 'the shop is not closed');
  console.log('3 closing a shop asks in its own place, and then closes it');

  // 4. MarkX's staff.
  const made = (phone, name, role) => python('print(service.create_staff(db, raw_phone=sys.argv[1], name=sys.argv[2], role=StaffRole(sys.argv[3]), password=sys.argv[4], actor_user_id=None).totp_secret)', phone, name, role, STAFF_PASSWORD);
  const keys = { [BOSS]: made(BOSS, 'Abeba Boss (DEMO)', 'super_admin'), [OTHER]: made(OTHER, 'Bekele Other (DEMO)', 'super_admin') };
  made(HELPER, `Helper ${RUN} (DEMO)`, 'support');
  undo.push(() => python('db.execute(update(StaffMember).where(StaffMember.user_id.in_(select(User.id).where(User.phone.in_(sys.argv[1:])))).values(is_active=False))', ...[BOSS, OTHER, HELPER].map(e164)));
  const enter = async (who, phone) => {
    const page = await open(who);
    await page.goto(`${BASE}/en/admin/sign-in`, { waitUntil: 'networkidle' });
    await page.fill('input[name=phone]', phone);
    await page.fill('input[name=password]', STAFF_PASSWORD);
    await page.fill('input[name=totp]', totp(keys[phone]));
    await page.getByRole('button', { name: 'Sign in', exact: true }).tap();
    await page.waitForURL(/\/en\/admin(?!\/sign-in)/);
    return page;
  };
  const boss = await enter('the super administrator', BOSS), other = await enter('the other one', OTHER);
  const asBoss = caller(boss);
  const KEY = 'search.suggestions_per_ip_per_minute';
  // The message names the setting by what it is, never by its key (D-200).
  const IN_WORDS = { en: 'Name suggestions one network address may ask for per minute, as a buyer types', am: 'ገዢ ሲጽፍ አንድ የኔትወርክ አድራሻ በደቂቃ ሊጠይቃቸው የሚችላቸው የስም ጥቆማዎች' };
  const was = (await done(asBoss('GET', '/api/v1/admin/settings'), 'the settings')).find((one) => one.key === KEY).value;
  undo.push(() => python('settings_store.set_setting(db, sys.argv[1], int(sys.argv[2]))', KEY, `${was}`));
  for (const [at, lang] of LANGS.entries()) {
    const t = words[lang], a = t.askAgain, next = was + at + 1;
    later(BOSS);
    await boss.goto(`${BASE}/${lang}/admin/settings#${KEY}`, { waitUntil: 'networkidle' });
    const setting = main(boss).locator(`li[id="${KEY}"]`);
    await setting.locator('input[name=value]').fill(`${next}`);
    await button(setting, t.admin.save).tap();
    await asks(setting).getByText(`${a.all} ${a.holds}`, { exact: true }).waitFor();
    await inTheField(boss, `a setting (${lang})`);
    expect(await setting.locator('input[name=value]').inputValue() === `${next}`, 'what was typed is gone');
    await checked(boss, `a setting asks (${lang})`);
    await shot(boss, setting, 'setting', lang);
    await asks(setting).getByLabel(a.staffPassword).fill('not the staff password');
    await button(setting, t.admin.save).tap();
    await setting.getByRole('alert').filter({ hasText: t.apiErrors.staff_password_wrong }).waitFor();
    expect((await asBoss('GET', '/api/v1/admin/settings')).body.find((one) => one.key === KEY).value === was + at, 'a wrong password changed the setting');
    await asks(setting).getByLabel(a.staffPassword).fill(STAFF_PASSWORD);
    await button(setting, t.admin.save).tap();
    await setting.getByText(t.admin.done).waitFor();
    // The next steps ask for nothing: another role for somebody, switched off, and on again.
    await boss.goto(`${BASE}/${lang}/admin/staff`, { waitUntil: 'networkidle' });
    const member = () => main(boss).locator('li').filter({ hasText: `Helper ${RUN}` });
    await member().locator('select[name=role]').selectOption(lang === 'am' ? 'finance' : 'support');
    await button(member(), t.admin.changeRole).tap();
    await member().getByText(t.admin.done).waitFor();
    later(BOSS); // switching somebody off never asks
    await member().locator('input[name=reason]').fill('Demo reason');
    await button(member(), t.admin.switchOff).tap();
    await button(member(), t.admin.switchOn).waitFor();
    await member().locator('input[name=reason]').fill('Demo reason, back');
    await button(member(), t.admin.switchOn).tap();
    await asks(member()).getByText(`${a.staff} ${a.holds}`, { exact: true }).waitFor();
    await inTheField(boss, `switching on (${lang})`);
    await checked(boss, `switching somebody on asks (${lang})`);
    await shot(boss, asks(member()), 'staff', lang);
    await asks(member()).getByLabel(a.staffPassword).fill(STAFF_PASSWORD);
    await button(member(), t.admin.switchOn).tap();
    await button(member(), t.admin.switchOff).waitFor();
    // Everything of the staff page in a browser that has just answered: a link asks for nothing.
    await button(main(boss).locator('[data-invitations]'), t.invite.make).tap();
    await main(boss).locator('[data-team-link]').waitFor();
    const n = t.notifications;
    await other.goto(`${BASE}/${lang}/account?show=messages`, { waitUntil: 'networkidle' });
    for (const text of [
      said(n.staff_setting, { who: 'Abeba Boss (DEMO)', key: IN_WORDS[lang], value: `${next}` }),
      said(n.staff_team_role, { who: 'Abeba Boss (DEMO)', person: `Helper ${RUN} (DEMO)`, role: t.labels.staffRole[lang === 'am' ? 'finance' : 'support'] }),
      said(n.staff_team_taken_off, { who: 'Abeba Boss (DEMO)', person: `Helper ${RUN} (DEMO)` }),
    ]) await main(other).getByText(text).first().waitFor();
    await accessible(other, `the other super administrator's messages (${lang})`);
    await shot(other, main(other).getByText(said(n.staff_setting, { who: 'Abeba Boss (DEMO)', key: IN_WORDS[lang], value: `${next}` })), 'others-are-told', lang);
    await boss.goto(`${BASE}/${lang}/account?show=messages`, { waitUntil: 'networkidle' });
    expect(!(await main(boss).innerText()).includes('Abeba Boss'), 'somebody is told of the own step');
  }
  for (const one of (await asBoss('GET', '/api/v1/admin/staff/invitations')).body.filter((one) => one.mine)) await asBoss('DELETE', `/api/v1/admin/staff/invitations/${one.id}`);
  console.log('4 staff: the staff password in the same form, once for several steps; switching off never asks; the others are told');

  nothingElseWentWrong([
    ...Array(LANGS.length).fill(['the owner', 403]), ...Array(LANGS.length * 2).fill(['the owner', 422]), ...Array(refusals).fill(['the owner', 400]),
    ...Array(LANGS.length).fill(['who closes', 422]), ...Array(LANGS.length * 2).fill(['the super administrator', 422]), ...Array(LANGS.length).fill(['the super administrator', 403]),
  ]);
  console.log('IMPORTANT STEPS: ALL PASSED');
} finally {
  await browser.close();
  for (const back of undo.reverse()) back();
}
