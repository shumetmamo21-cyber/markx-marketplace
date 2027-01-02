// MarkX inside Telegram (D-202), on a phone, in a real browser against a running API (8000) and web app
// (3000) filled by scripts/seed_demo.py (DEMO data). Telegram and its app are played by
// `telegram-app.mjs`: nothing is sent to Telegram, and nothing here proves how a real one behaves.
//
//   MARKX_TELEGRAM_BOT_TOKEN=... MARKX_TELEGRAM_BOT_USERNAME=... MARKX_TELEGRAM_WEBHOOK_SECRET=... \
//     node e2e/inside-telegram.mjs [screenshot-folder]
//
// 1. A line in a channel opens the product inside Telegram, with its version. Whoever is new looks
//    around and fills the cart; nobody was made or asked.
// 2. At the order they are asked once, with two buttons. One press, and they are in, with their cart.
//    The number comes from Telegram with one press; Telegram's own question comes when the order is
//    placed and not before; the news of the order goes into the chat.
// 3. The next time they are in at once. The button of the bot opens the order.
// 4. Another Telegram account on the same phone is somebody else. Data that is old or used opens nothing.
// 5. Somebody with an email address signs in with it, and a code from the bot connects this Telegram.
// 6. A shop: orders, prices, stock, questions and its price list, which goes into the chat with links that
//    open inside; its sign goes there as a picture; what is printed opens in the browser.
// 7. The staff area opens in the browser, never there.
// 8. In a frame of Telegram's own site one button opens the page beside it; no other site may frame it,
//    and no other page may stand in a frame there.
// 9. A browser inside Telegram, with the same cookies, is an ordinary browser. As long as the bot is not
//    prepared, every link is that of the site.
// 10. A link that was passed on, with somebody else's start-up data behind it, signs nobody in or out:
//    not in a browser, and not inside Telegram, where another page led to it. Whoever opens one that
//    Telegram did not confirm goes on as nobody, and not as the one before.
// 11. A shop owner who has only Telegram, and never pressed Start, applies. The page does not promise an
//    answer there that cannot come. Telegram's question comes when the application is sent, and then
//    what was decided is in the chat (D-207).
// 12. An iPhone older than iOS 16.4 does not say which site led to a page. There the first page asks
//    "Go on as …?", and nobody is signed in or out before somebody has answered (D-211).
import { randomInt } from 'node:crypto';
import { createRequire } from 'node:module';

import { BRAND, messages } from './name.mjs';
import { accessible, BASE, caller, expect, main, nothingElseWentWrong, PHONE, SHOPS, signIn } from './phone.mjs';
import { choosePlace } from './place.mjs';
import { codeOf, typeCode } from './telegram-code.mjs';
import { BOT, goneOn, prepared, python, sentTo, startUp, telegramApp, telegramSends } from './telegram-app.mjs';

const { chromium } = createRequire(import.meta.url)('playwright');
const shots = process.argv[2];
const WORDS = { en: messages('en'), am: messages('am') };
const { en, am } = WORDS;
const SHOP = 'piassa-electronics';
const id = () => 7_000_000_000 + randomInt(900_000_000);
const HANNA = { id: id(), name: 'Hanna', language: 'am' };
const DAWIT = { id: id(), name: 'Dawit', language: 'en' };
const SARA = { id: id(), name: 'Sara', language: 'en' };
const ABEL = { id: id(), name: 'Abel', language: 'am' };
const RUTH = { id: id(), name: 'Ruth', language: 'am' };
const OLDER = { id: id(), name: 'Yonas', language: 'am' };
const OWNER = { id: id(), name: 'Kebede', language: 'en' };
const EMAIL = `sara-${randomInt(1e9)}@journey.example`;
// Hers alone: a number that another account has stays with that one.
const NUMBER = `9${randomInt(1e7, 9.9e7)}`;
const PASSWORD = 'journey-only-password-1';
const refusals = [['Yonas', 401], ['Yonas', 401], ['Sara', 401], ['Hanna', 401], ['Dawit', 401], ['Abel', 401], ['Ruth', 401]]; // asked who they are, before anybody was signed in
const question = (page) => page.locator('[data-sign-in-inside=new]');
const button = (page, name) => main(page).getByRole('button', { name, exact: true });

const shot = async (page, name, lang) => {
  if (!shots) return;
  await page.screenshot({ path: `${shots}/inside-telegram-${name}-phone-${lang}.png`, fullPage: true });
  await page.setViewportSize({ width: 1024, height: 768 });
  await page.waitForTimeout(150);
  await page.screenshot({ path: `${shots}/inside-telegram-${name}-desktop-${lang}.png`, fullPage: true });
  await page.setViewportSize({ width: 360, height: 740 });
};
const looked = async (page, label) => {
  await page.waitForTimeout(300);
  await accessible(page, label);
  await page.setViewportSize({ width: 320, height: 640 });
  await accessible(page, `${label}, 320 pixels`);
  await page.setViewportSize({ width: 360, height: 740 });
};
const who = async (page) => (await caller(page)('GET', '/api/v1/me')).body;

const browser = await chromium.launch();
try {
  prepared(true);
  const open = await browser.newPage();
  const search = await (await fetch(`${BASE}/api/v1/search?q=&lang=en&limit=50`)).json();
  let line;
  for (const { slug } of search.results) {
    const { offers } = await (await fetch(`${BASE}/api/v1/catalog/products/${slug}/offers?zone=bole`)).json();
    const one = offers.find((offer) => offer.store_slug === SHOP && offer.in_stock && !offer.digital_delivery && offer.made_to_order_days === null && offer.delivery_method === 'seller_rider');
    if (one) { line = { slug, variant: one.variant_id, offer: one.offer_id ?? one.id }; break; }
  }
  expect(line, 'the demo shop sells nothing that this journey needs');

  // 1. From a line in a channel.
  const phone = await telegramApp(browser, HANNA, { says: { number: `251${NUMBER}` } });
  const link = `https://t.me/${BOT}?startapp=am_p_${line.slug}_${line.variant.replaceAll('-', '')}`;
  let page = await phone.press(link);
  await goneOn(page);
  expect(page.url() === `${BASE}/am/p/${line.slug}?variant=${line.variant}`, `the line led to ${page.url()}`);
  expect(await who(page).then((me) => !me?.id), 'somebody was signed in without a yes');
  await page.waitForFunction(() => window.markxTg);
  for (const event of ['web_app_ready', 'web_app_expand']) expect(await phone.told(event), `Telegram was not told ${event}`);
  expect(await phone.told('web_app_setup_back_button', (one) => one.is_visible === true), 'no Back button');
  expect(await phone.told('web_app_setup_swipe_behavior', (one) => one.allow_vertical_swipe === false), 'a scroll may close the page');
  await looked(page, 'a product inside Telegram (am)');
  await shot(page, 'product', 'am');
  await main(page).locator('form').getByRole('button', { name: am.product.addToCart }).first().tap();
  await page.waitForFunction(() => document.querySelector('header')?.textContent?.match(/[1-9]/));
  console.log('1 a line in a channel opens the product inside Telegram, and whoever is new only looks around');

  // 2. The order.
  await page.goto(`${BASE}/am/checkout`);
  const box = page.locator('[data-sign-in-inside=new]');
  await box.waitFor();
  expect((await box.innerText()).includes('Hanna'), 'the question does not say who they are');
  for (const lang of ['en', 'am']) {
    await page.goto(`${BASE}/${lang}/sign-in?next=/${lang}/checkout`);
    await box.waitFor();
    const words = (await main(page).innerText()).toLowerCase();
    expect(await box.getByRole('button').count() === 2, 'more or less than two buttons');
    expect(!(await main(page).locator('input').count()), 'something is to be typed');
    expect(!words.includes(WORDS[lang].auth.telegram.start.toLowerCase()), 'the way of the website stands there as well');
    await looked(page, `the one question (${lang})`);
    await shot(page, 'question', lang);
  }
  await button(page, am.telegramApp.create).tap();
  await page.waitForURL(`${BASE}/am/checkout`);
  const hanna = await who(page);
  expect(hanna.name === 'Hanna' && hanna.phone === null && hanna.email === null, `the account: ${JSON.stringify(hanna)}`);
  expect(phone.last('web_app_request_write_access') === undefined, 'Telegram asked before the order');
  await page.locator('input[name=recipient]').fill('Hanna Bekele');
  await page.locator('input[name=landmark]').fill('Demo building, second floor');
  const mine = page.locator('[data-phone-from-telegram]');
  await mine.first().waitFor();
  expect(await mine.count() === 1, 'the button for the number stands more than once');
  await mine.first().tap();
  await main(page).getByText(am.telegramApp.phoneHere, { exact: true }).waitFor();
  expect(await page.locator('input[name=phone]').inputValue() === `0${NUMBER}`, 'the number is not in the field');
  await looked(page, 'the checkout inside Telegram (am)');
  await shot(page, 'checkout', 'am');
  await choosePlace(page, 'Bole Medhanialem');
  await button(page, am.checkout.saveAddress).tap();
  await button(page, am.checkout.review).first().tap();
  const place = main(page).getByRole('button', { name: new RegExp(`^${am.checkout.place}`) });
  await place.waitFor();
  expect(phone.last('web_app_request_write_access') === undefined, 'Telegram asked before the order');
  await place.tap();
  await page.waitForURL(/\/am\/orders\/[0-9a-f-]{36}/);
  const order = page.url().split('/').at(-1).split('?')[0];
  await phone.told('web_app_request_write_access');
  expect(phone.asked.filter(([event]) => event === 'web_app_request_write_access').length === 1, 'Telegram did not ask once');
  python('from markx.worker import runner; runner.main(["--once"])');
  const news = sentTo(HANNA.id);
  const placed = news.find((one) => one.template === 'order.placed');
  expect(placed, `the news did not go into the chat: ${JSON.stringify(news.map((one) => one.template))}`);
  const press = placed.reply_markup.inline_keyboard[0][0];
  expect(press.web_app?.url === `${BASE}/am/tg?to=${encodeURIComponent(`/am/orders/${order}`)}`, `the button leads to ${JSON.stringify(press)}`);
  await looked(page, 'the order inside Telegram (am)');
  await shot(page, 'order', 'am');
  console.log('2 one question with two buttons, one press, the number from Telegram, its own question with the order, and the news in the chat');

  // 3. The next time.
  page = await phone.open(press.web_app.url);
  await goneOn(page);
  expect(page.url() === `${BASE}/am/orders/${order}`, `the button opened ${page.url()}`);
  expect((await who(page)).id === hanna.id, 'somebody else');
  // Back closes the page when nothing is behind it.
  await page.waitForFunction(() => window.markxTg);
  // Behind it is a menu that closes, or a tap that is taken back: then the page stays (D-118, D-123).
  const back = () => page.evaluate(() => window.Telegram.WebView.receiveEvent('back_button_pressed', null));
  const menu = page.locator('dialog[open]');
  await page.locator('header').getByRole('button', { name: am.menu.button, exact: true }).tap();
  await menu.waitFor();
  await back();
  await menu.waitFor({ state: 'detached' });
  await page.evaluate(() => { history.pushState({ markxOpening: true }, ''); });
  await back();
  await page.waitForTimeout(900);
  expect(phone.last('web_app_close') === undefined, 'Back closed the whole page and not what was open on it');
  await page.evaluate(() => {
    history.back = () => {}; // this browser has an empty page behind the first one, and Telegram has not
    window.Telegram.WebView.receiveEvent('back_button_pressed', null);
  });
  await page.waitForTimeout(900);
  expect(await phone.told('web_app_close'), 'Back on the first page does nothing');
  // A second order asks for nothing any more.
  expect((await caller(page)('GET', '/api/v1/telegram-app')).body.ask_to_write === false, 'they would be asked once more');
  // A phone without a clipboard, a number to call, and the map.
  await page.goto(`${BASE}/am/orders`);
  await page.waitForFunction(() => window.markxTg);
  await page.evaluate(() => { document.body.insertAdjacentHTML('beforeend', '<a id="t1" href="tel:+251911000903">x</a><a id="t2" href="geo:9.01,38.76?q=9.01,38.76">x</a><a id="t3" href="https://t.me/somebody">x</a><a id="t4" href="https://wa.me/251911">x</a>'); });
  for (const one of ['t2', 't3', 't4']) await page.locator(`#${one}`).dispatchEvent('click');
  expect(await phone.told('web_app_open_tg_link', (one) => one.path_full === '/somebody'), 'a chat does not open in Telegram');
  await phone.told('web_app_open_link', ({ url }) => url === 'https://wa.me/251911');
  const outside = phone.asked.filter(([event]) => event === 'web_app_open_link').map(([, { url }]) => url);
  expect(outside.some((url) => url.startsWith('https://www.openstreetmap.org/?mlat=9.01&mlon=38.76')) && outside.includes('https://wa.me/251911'), `outside: ${outside}`);
  await page.evaluate(() => { document.execCommand = (what) => { window.byHand = [what, document.activeElement.value]; return true; }; });
  await page.locator('#t1').dispatchEvent('click');
  await page.getByText('+251911000903').first().waitFor();
  console.log('3 the button of the bot opens the order, and its owner is in at once');

  // 4. Somebody else on the same phone.
  const other = await telegramApp(browser, DAWIT, { version: '6.7' });
  await other.context.addCookies(await phone.context.cookies());
  page = await other.press(`https://t.me/${BOT}?startapp=en_s_${SHOP}`);
  await goneOn(page);
  expect(page.url() === `${BASE}/en/s/${SHOP}`, `the shop's link led to ${page.url()}`);
  expect(!(await who(page))?.id, 'one Telegram account went on as another one');
  // An older Telegram: the number is typed, and the page says so.
  expect((await caller(page)('PUT', `/api/v1/cart/items/${line.offer}`, { quantity: 1 })).status === 200, 'the cart');
  await page.goto(`${BASE}/en/checkout/guest`);
  // Whoever orders without an account is promised no news in this chat, and is not asked.
  expect((await caller(page)('GET', '/api/v1/telegram-app')).body.ask_to_write === false, 'a guest would be asked');
  await page.locator('[data-phone-from-telegram]').first().tap();
  await page.getByText(en.telegramApp.phoneOld, { exact: true }).waitFor();
  const used = startUp(DAWIT);
  for (const [data, status] of [[startUp(DAWIT, { at: Date.now() - 6 * 60_000 }), 403], [used.replace('Dawit', 'Hanna'), 403], [used, 200]]) {
    const answer = await fetch(`${BASE}/api/v1/telegram-app/open`, { method: 'POST', headers: { 'Content-Type': 'application/json', 'X-MarkX-Client': 'web' }, body: JSON.stringify({ init_data: data }) });
    expect(answer.status === status, `start-up data: ${answer.status} for ${status}`);
  }
  const copied = await other.context.newPage();
  await copied.goto(`${BASE}/en/tg#${new URLSearchParams({ tgWebAppData: used, tgWebAppVersion: '8.0', tgWebAppPlatform: 'ios' })}`);
  refusals.push(['Dawit', 403]);
  await copied.locator('[data-entry=failed]').waitFor();
  await copied.getByText(en.apiErrors.telegram_data_used, { exact: true }).waitFor();
  expect(!copied.url().includes('#'), 'the data stands in the address');
  await looked(copied, 'data that was used (en)');
  await shot(copied, 'not-signed-in', 'en');
  // Whoever was signed in here before does not stay: this may be somebody else.
  await goneOn(await phone.open('/en/tg?to=/en'));
  await other.context.addCookies(await phone.context.cookies());
  expect((await who(copied)).id === hanna.id, 'nobody is signed in on this phone');
  await button(copied, en.telegramApp.goOn).tap();
  await copied.waitForURL((url) => !url.pathname.endsWith('/tg'));
  expect(!(await who(copied))?.id, 'they went on as the one before');
  console.log('4 another Telegram account on the same phone is somebody else, and old, changed or used data opens nothing');

  // 5. An account with an email address.
  const home = await browser.newContext();
  const atHome = await home.newPage();
  await atHome.goto(`${BASE}/en/register`);
  await atHome.locator('input[name=name]').fill('Sara Alemu');
  await atHome.locator('input[name=email]').fill(EMAIL);
  await atHome.locator('input[name=password]').first().fill(PASSWORD);
  await atHome.getByRole('button', { name: en.email.create, exact: true }).click();
  await atHome.waitForURL(/\/en\/account/);
  const sara = await telegramApp(browser, SARA, { platform: 'ios', serviceWorkers: 'block' }); // what is played here goes past a worker
  page = await sara.press(`https://t.me/${BOT}?startapp=en_x_${Buffer.from('register').toString('base64url')}`);
  await page.locator('[data-sign-in-inside=new]').waitFor();
  await button(page, en.telegramApp.withEmail).tap();
  await looked(page, 'the email address inside Telegram (en)');
  await shot(page, 'email', 'en');
  await page.locator('input[name=email]').fill(EMAIL);
  await page.locator('input[name=password]').fill('not the right one');
  await button(page, en.telegramApp.enter).tap();
  refusals.push(['Sara', 401]);
  await main(page).getByRole('alert').waitFor();
  await page.locator('input[name=password]').fill(PASSWORD);
  await button(page, en.telegramApp.enter).tap();
  // They are in, and nothing was connected. That takes a code from the bot, in the Telegram that is
  // really on this phone (D-130).
  await page.locator('[data-sign-in-inside=connect]').waitFor();
  await looked(page, 'signed in, and not connected yet (en)');
  await shot(page, 'connect', 'en');
  expect((await who(page)).email === EMAIL, 'not their account');
  expect((await caller(page)('GET', '/api/v1/me/telegram')).body.state !== 'connected', 'connected without the code');
  await main(page).getByRole('link', { name: en.telegramApp.connect, exact: true }).tap();
  await page.waitForURL(/\/en\/account/);
  await page.waitForFunction(() => window.markxTg);
  await button(page, en.account.telegram.connect).tap();
  await page.locator('a[href^="https://t.me/"]').first().tap();
  const start = new URLSearchParams((await sara.told('web_app_open_tg_link', (one) => one.path_full.includes('?start='))).path_full.split('?')[1]).get('start');
  const told = await telegramSends(SARA, { text: `/start ${start}` });
  await typeCode(page, codeOf(told));
  await main(page).getByText(en.account.telegram.nowConnected).first().waitFor();
  // Signed out, one press brings them back; from a page that has been open for long, Telegram has to.
  await caller(page)('POST', '/api/v1/auth/sign-out');
  await page.goto(`${BASE}/en/sign-in`);
  await page.locator('[data-sign-in-inside=connected]').waitFor();
  await looked(page, 'signing in again (en)');
  python('from sqlalchemy import text\nfrom markx.core.db import session_scope\nwith session_scope() as db: db.execute(text("update telegram_app_visits set created_at = created_at - interval \'11 minutes\'"))');
  await page.goto(`${BASE}/en/sign-in?next=/en/orders`);
  await page.locator('[data-sign-in-inside=again]').waitFor();
  await looked(page, 'a page that was open for long (en)');
  await shot(page, 'open-again', 'en');
  await button(page, en.telegramApp.again).tap();
  await page.waitForTimeout(700);
  expect(await sara.told('web_app_open_tg_link', (one) => one.path_full === `/${BOT}?startapp=en_x_${Buffer.from('orders').toString('base64url')}`), `opened again: ${JSON.stringify(sara.last('web_app_open_tg_link'))}`);
  console.log('5 an account with an email address is connected once, and one press brings its owner back');

  // 6. A shop's day.
  const desk = await browser.newContext(PHONE);
  const owner = await desk.newPage();
  await owner.goto(`${BASE}/en/sign-in?next=/en/seller`);
  await signIn(owner, SHOPS[SHOP]);
  await owner.waitForURL((url) => !url.pathname.endsWith('/sign-in'));
  python(`
import sys
from sqlalchemy import text
from markx.core.db import session_scope
with session_scope() as db:
    db.execute(text("update users set telegram_id = null, telegram_linked_at = null where telegram_id is not null and phone = '+251911000903'"))
    db.execute(text("alter table users disable trigger user"))
    db.execute(text("update users set telegram_id = :t, bound_telegram_id = :t, telegram_linked_at = now() where phone = '+251911000903'"), {"t": int(sys.argv[1])})
    db.execute(text("alter table users enable trigger user"))
`.replaceAll('session_scope', 'superuser_scope').replace('from markx.core.db import superuser_scope', `
import os
from contextlib import contextmanager
from sqlalchemy import create_engine
@contextmanager
def superuser_scope():
    engine = create_engine(f"postgresql+psycopg://{os.environ.get('PGUSER', 'postgres')}:{os.environ.get('PGPASSWORD', 'postgres_dev_only')}@127.0.0.1:5432/markx")
    with engine.begin() as connection: yield connection`), OWNER.id);
  const shop = await telegramApp(browser, OWNER);
  page = await shop.open(`/en/tg?to=${encodeURIComponent('/en/seller')}`);
  await goneOn(page);
  const me = await who(page);
  const seller = me.sellers.find((one) => one.store_slug === SHOP).seller_id;
  for (const where of ['', '/orders', '/offers', '/listings/new', '/questions', '/hours', '/bills', '/price-list']) {
    await page.goto(`${BASE}/en/seller/${seller}${where}`);
    await page.waitForFunction(() => window.markxTg);
    expect(page.url() === `${BASE}/en/seller/${seller}${where}`, `${where} led to ${page.url()}`);
  }
  for (const lang of ['am', 'en']) {
    await page.goto(`${BASE}/${lang}/seller/${seller}/price-list`);
    await button(page, WORDS[lang].telegramApp.listChat).waitFor();
    await looked(page, `the price list inside Telegram (${lang})`);
    await shot(page, 'price-list', lang);
  }
  await button(page, en.telegramApp.listChat).tap();
  await main(page).getByText(en.telegramApp.listSent, { exact: true }).waitFor();
  const list = sentTo(OWNER.id).findLast((one) => one.to_chat === 'sendMessage');
  expect(list.entities.length > 1 && list.entities.every(({ url }) => url.startsWith(`https://t.me/${BOT}?startapp=en_`)), 'the links of the list do not open inside');
  // Whoever gets it presses one: it opens the product.
  const reader = await phone.press(list.entities[0].url);
  await goneOn(reader);
  expect(/\/en\/p\/[a-z0-9-]+\?variant=[0-9a-f-]{36}$/.test(reader.url()), `a line of the list led to ${reader.url()}`);
  // Its sign.
  await page.goto(`${BASE}/en/seller/${seller}/store`);
  await page.waitForFunction(() => window.markxTg);
  expect((await main(page).getByRole('link', { name: en.share.telegram }).getAttribute('href')).includes(encodeURIComponent(`https://t.me/${BOT}?startapp=en_s_${SHOP}`)), 'sharing in Telegram gives the usual link');
  expect(await main(page).locator('[data-share] input[readonly]').inputValue() === `${BASE}/en/s/${SHOP}`, 'the link for everywhere else changed');
  const sheet = page.locator('dialog[data-other-ways]');
  await main(page).getByRole('link', { name: en.share.qrDownload }).tap();
  await sheet.waitFor();
  await looked(page, 'what Telegram cannot save (en)');
  await shot(page, 'other-ways', 'en');
  await sheet.getByRole('button', { name: en.telegramApp.fileChat }).tap();
  await sheet.getByText(en.telegramApp.fileSent, { exact: true }).waitFor();
  await sheet.getByRole('button', { name: en.telegramApp.close }).tap();
  await page.locator('[data-card=telegram]').tap();
  await sheet.waitFor();
  // Somebody reads it slowly. The page itself throws its picture away after ten seconds.
  await page.waitForTimeout(11_000);
  await sheet.getByRole('button', { name: en.telegramApp.fileChat }).tap();
  await sheet.getByText(en.telegramApp.fileSent, { exact: true }).waitFor();
  const [qr, card] = sentTo(OWNER.id).filter((one) => one.file);
  expect(qr.to_chat === 'sendDocument' && card.to_chat === 'sendPhoto' && qr.bytes > 1000 && card.bytes > 10_000, `sent: ${JSON.stringify([qr, card])}`);
  expect([qr, card].every(({ caption }) => caption === `https://t.me/${BOT}?startapp=en_s_${SHOP}`), 'the picture has no link that opens inside');
  shop.asked.length = 0;
  await sheet.getByRole('button', { name: en.telegramApp.fileBrowser }).tap();
  expect(await shop.told('web_app_open_link', (one) => one.url === page.url()), 'the browser opens something else');
  // Printing, and Telegram's own place of the phone.
  await page.evaluate(() => window.markxTg.print());
  await sheet.getByText(en.telegramApp.printLead, { exact: true }).waitFor();
  await sheet.getByRole('button', { name: en.telegramApp.close }).tap();
  // What was bought and is fetched as a file opens in the browser.
  await page.evaluate(() => window.markxTg.outside());
  await sheet.getByText(en.telegramApp.boughtLead, { exact: true }).waitFor();
  shop.asked.length = 0;
  await sheet.getByRole('button', { name: en.telegramApp.fileBrowser }).tap();
  expect(await shop.told('web_app_open_link', (one) => one.url === page.url()), 'the browser opens another page than the order');
  shop.says.place = { latitude: 9.0123456, longitude: 38.7654321, horizontal_accuracy: 12 };
  const found = await page.evaluate(() => new Promise((done, no) => navigator.geolocation.watchPosition(({ coords }) => done([coords.latitude, coords.accuracy]), no)));
  expect(found[0] === 9.0123456 && found[1] === 12, `the place: ${found}`);
  console.log('6 a shop does its day there: its pages, its price list and its sign in the chat, and the browser for what is printed');

  // 7. Staff.
  await page.goto(`${BASE}/en/admin/orders?show=all`);
  await page.locator('[data-staff-in-the-browser]').waitFor();
  await page.waitForFunction(() => window.markxTg);
  await looked(page, 'the staff area inside Telegram (en)');
  await shot(page, 'staff', 'en');
  await main(page).getByRole('link', { name: en.telegramApp.frameOpen }).tap();
  expect(await shop.told('web_app_open_link', (one) => one.url === `${BASE}/en/admin/orders?show=all`), `the staff area opens at ${JSON.stringify(shop.last('web_app_open_link'))}`);
  console.log('7 the staff area opens in the browser');

  // 8. Telegram in a browser.
  // This browser would not let another site show one of this machine's own at all, whatever that says.
  const framing = await chromium.launch({ args: ['--disable-features=LocalNetworkAccessChecks,BlockInsecurePrivateNetworkRequests'] });
  const web = await framing.newContext();
  const frame = async (house, address) => {
    const tab = await web.newPage();
    await tab.route(`${house}/**`, (route) => route.fulfill({ contentType: 'text/html', body: `<!doctype html><title>x</title><script>window.heard = []; addEventListener('message', (event) => window.heard.push(event.data));</script><iframe src="${address}" width="360" height="600" sandbox="allow-scripts allow-same-origin allow-forms allow-popups"></iframe>` }));
    await tab.goto(`${house}/k/`);
    await tab.waitForTimeout(2_500);
    return tab;
  };
  const data = new URLSearchParams({ tgWebAppData: startUp(HANNA), tgWebAppVersion: '8.0', tgWebAppPlatform: 'web' });
  let tab = await frame('https://web.telegram.org', `${BASE}/en/tg?to=${encodeURIComponent('/en/orders')}#${data}`);
  const inner = tab.frameLocator('iframe');
  await inner.locator('[data-entry=frame]').waitFor();
  await inner.getByRole('link', { name: en.telegramApp.frameOpen }).click();
  // What one page says to another arrives a moment later.
  await tab.waitForFunction(() => window.heard.some((one) => one.includes('web_app_open_link')));
  const heard = await tab.evaluate(() => window.heard.map((one) => JSON.parse(one)));
  expect(heard.some(({ eventType, eventData }) => eventType === 'web_app_open_link' && eventData.url === `${BASE}/en/orders`), `Telegram's site heard ${JSON.stringify(heard)}`);
  if (shots) await tab.screenshot({ path: `${shots}/inside-telegram-frame-desktop-en.png` });
  tab = await frame('https://evil.example', `${BASE}/en/tg`);
  expect(await tab.frames()[1].locator('[data-entry]').count() === 0, 'another site has it in a frame');
  tab = await frame('https://web.telegram.org', `${BASE}/en`);
  expect(await tab.frames()[1].locator('header').count() === 0, 'another page stands in a frame');
  await framing.close();
  console.log('8 where Telegram runs in a browser one button opens the page beside it, and nobody else frames it');

  // 9. A browser inside Telegram, and a bot that is not prepared.
  const plain = await browser.newContext(PHONE);
  await plain.addCookies(await phone.context.cookies());
  const ordinary = await plain.newPage();
  await ordinary.goto(`${BASE}/en/admin`, { waitUntil: 'networkidle' });
  await ordinary.waitForURL(/\/en\/admin\/sign-in/);
  expect(await ordinary.locator('[data-staff-in-the-browser]').count() === 0, 'an ordinary browser is kept from the staff area');
  expect(!(await plain.cookies()).some(({ name }) => name === 'markx_in_tg'), 'the mark stays');
  await open.goto(`${BASE}/en/tg?to=${encodeURIComponent('/en/help')}`);
  await open.waitForURL(`${BASE}/en/help`);
  await open.goto(`${BASE}/en/tg?to=${encodeURIComponent('//evil.example')}`);
  await open.waitForURL((url) => url.href === `${BASE}/en` || url.href === `${BASE}/am`);
  prepared(false);
  await open.goto(`${BASE}/en/s/${SHOP}/share`);
  expect((await main(open).getByRole('link', { name: en.share.telegram }).getAttribute('href')).includes(encodeURIComponent(`${BASE}/en/s/${SHOP}`)), 'the link does not lead to the site');
  console.log('9 a browser inside Telegram is an ordinary one, and until the bot is prepared every link is that of the site');

  // 10. A link that somebody passed on, with their own start-up data behind it.
  const theirs = () => `${BASE}/en/tg?to=${encodeURIComponent('/en/account')}#${new URLSearchParams({ tgWebAppData: startUp(DAWIT), tgWebAppVersion: '8.0', tgWebAppPlatform: 'android' })}`;
  await atHome.goto(theirs());
  await atHome.waitForURL(/\/en\/account/);
  expect((await who(atHome)).email === EMAIL, 'a link signed somebody out of their own browser');
  // Inside Telegram another bot's page leads there.
  page = await sara.open('/en/tg?to=/en/account');
  await goneOn(page);
  expect((await who(page)).email === EMAIL, 'the owner is not in');
  await page.route('https://evil.example/**', (route) => route.fulfill({ contentType: 'text/html', body: '<!doctype html><title>x</title>' }));
  await page.goto('https://evil.example/');
  await page.evaluate((address) => { location.href = address; }, theirs());
  await page.waitForURL(/\/en\/account/);
  expect((await who(page)).email === EMAIL, 'the page of another bot signed somebody else in');
  // The same data inside the address that the entry goes on to; in a link of the bot itself; and in the
  // one where signing in leads back to.
  const older = async (app, address, how) => {
    await app.context.route(/\/tg(?:\?|$)/, async (route) => {
      const headers = Object.fromEntries(Object.entries(route.request().headers()).filter(([name]) => !name.startsWith('sec-fetch-')));
      await route.fulfill({ response: await route.fetch({ headers }) });
    });
    const opened = await app.open(address, how);
    await opened.locator('[data-entry=ask]').waitFor();
    return opened;
  };
  for (const [whose, lang] of [[OLDER, 'am'], [SARA, 'en']]) {
    const old = await telegramApp(browser, whose, { platform: 'ios', serviceWorkers: 'block' }); // what is played here goes past a worker
    const say = WORDS[lang].telegramApp;
    page = await older(old, `/${lang}/tg?to=/${lang}/help`);
    await main(page).getByRole('heading', { name: say.askTitle.replace('{name}', whose.name) }).waitFor();
    expect((await old.context.cookies()).every(({ name }) => !/session|in_tg_visit/.test(name)), 'somebody was signed in before they said so');
    await looked(page, `an older iPhone asks (${lang})`);
    await shot(page, 'older-iphone', lang);
    await button(page, say.goOn).tap();
    await page.waitForURL(`${BASE}/${lang}/help`);
    expect(!(await who(page)).id, 'who went on without signing in is signed in');
    page = await old.open(`/${lang}/tg?to=/${lang}/help`);
    await button(page, say.askYes).tap();
    await page.waitForURL(`${BASE}/${lang}/help`);
    expect(whose !== SARA || (await who(page)).email === EMAIL, 'yes did not sign its person in');
    // And a page that a button of the bot opens by itself.
    await old.context.unrouteAll();
    await old.context.route(/\/(am|en)\/help$/, async (route) => {
      const headers = Object.fromEntries(Object.entries(await route.request().allHeaders()).filter(([name]) => !name.startsWith('sec-fetch-') && !name.startsWith(':')));
      await route.fulfill({ response: await route.fetch({ headers }) });
    });
    page = await old.open(`/${lang}/help`);
    await page.locator('dialog[data-who-first]').waitFor();
    await looked(page, `an older iPhone asks on any page (${lang})`);
    await page.getByRole('dialog').getByRole('button', { name: say.askYes, exact: true }).tap();
    await page.locator('dialog[data-who-first]').waitFor({ state: 'detached' });
    await page.waitForTimeout(700);
    expect(whose !== SARA || (await who(page)).email === EMAIL, 'yes did not keep its person signed in');
    await old.context.close();
  }
  console.log('12 on an older iPhone nobody is signed in before they said that they go on');
  const hidden = () => `/en/help#${new URLSearchParams({ tgWebAppData: startUp(DAWIT) })}`;
  page = await sara.open(`/en/tg?to=${encodeURIComponent(hidden())}`);
  await page.waitForURL(`${BASE}/en/help`);
  await page.waitForTimeout(1_500);
  expect((await who(page)).email === EMAIL, 'data inside to= signed somebody else in');
  page = await sara.press(`https://t.me/${BOT}?startapp=en_x_${Buffer.from(hidden().slice(4)).toString('base64url')}`);
  await page.waitForURL(`${BASE}/en/help`);
  await page.waitForTimeout(1_500);
  expect((await who(page)).email === EMAIL, 'data inside a link of the bot signed somebody else in');
  // Even an address of this site that carries it, whoever wrote it there.
  await page.evaluate((address) => { location.href = address; }, `${BASE}/en/rules${hidden().slice(8)}`);
  await page.waitForURL((url) => url.pathname === '/en/rules' && !url.hash);
  await page.waitForTimeout(1_500);
  expect((await who(page)).email === EMAIL, 'a page of this site led to somebody else');
  console.log('10 a link that was passed on signs nobody in or out');

  // 11. An application from there.
  const applies = async (person, says) => {
    const theirs = await telegramApp(browser, person, { says });
    page = await theirs.press(`https://t.me/${BOT}?startapp=am_x_${Buffer.from('seller').toString('base64url')}`);
    await question(page).waitFor();
    await button(page, am.telegramApp.create).tap();
    await page.waitForURL(`${BASE}/am/seller`);
    const number = String(randomInt(1e7, 1e8));
    const ask = caller(page);
    const begun = await ask('POST', '/api/v1/seller/applications', { kind: 'business', legal_name: 'Example PLC', trade_name: `Example Shop ${number}`, tin: `00${number}`, licence_number: `AA/14/2/${number}/2019`, contact_phone: `09${number}`, shop_address: 'Merkato, example street, shop 9' });
    expect(begun.status === 201, `the application: ${JSON.stringify(begun)}`);
    const applied = begun.body.id;
    const png = await page.screenshot({ clip: { x: 0, y: 0, width: 64, height: 64 } });
    for (const kind of ['owner_id', 'business_licence', 'tin_certificate', 'shop_photo']) {
      const paper = await page.evaluate(async ([where, what, bytes]) => {
        const form = new FormData();
        form.append('doc_type', what);
        form.append('file', new Blob([new Uint8Array(bytes)], { type: 'image/png' }), 'photo.png');
        const csrf = decodeURIComponent(document.cookie.match(/markx_csrf=([^;]+)/)?.[1] ?? '');
        return (await fetch(where, { method: 'POST', body: form, headers: { 'X-MarkX-Client': 'web', 'X-CSRF-Token': csrf } })).status;
      }, [`/api/v1/seller/${applied}/documents`, kind, [...png]]);
      expect(paper === 201, `${kind}: ${paper}`);
    }
    const paid = await ask('PUT', `/api/v1/seller/${applied}/payout-account`, { kind: 'wallet', provider_name: 'telebirr', account_name: 'Example PLC', account_number: `09${number}` });
    expect(paid.status === 200, `the account: ${JSON.stringify(paid)}`);
    await page.goto(`${BASE}/am/seller/${applied}`);
    const send = button(page, am.seller.submit);
    await send.waitFor();
    expect(!(await main(page).getByText(am.reach.title).count()), 'somebody who has sent nothing is told that no answer comes');
    expect(theirs.last('web_app_request_write_access') === undefined, 'Telegram asked before the application was sent');
    await send.tap();
    await main(page).getByText(am.applying.nextTitle).waitFor();
    expect(theirs.asked.filter(([event]) => event === 'web_app_request_write_access').length === 1, 'Telegram did not ask once');
    return applied;
  };
  const answered = (applied, person) => {
    python(`
import sys, uuid
from markx.core.db import session_scope
from markx.sellers import service
from markx.sellers.models import Seller
with session_scope() as db:
    service._notify_owner(db, db.get_one(Seller, uuid.UUID(sys.argv[1])), "seller.documents_requested")
`, applied);
    python('from markx.worker import runner; runner.main(["--once"])');
    return sentTo(person.id).some((one) => one.template === 'seller.documents_requested');
  };
  // One says yes, and hears the answer there.
  const yes = await applies(ABEL, {});
  for (const lang of ['am', 'en']) {
    await page.goto(`${BASE}/${lang}/seller/${yes}`);
    await main(page).getByText(WORDS[lang].applying.nextTelegram).waitFor();
    expect(!(await main(page).getByText(WORDS[lang].reach.title).count()), 'somebody whom news reach is told that none do');
    await looked(page, `an application that is sent (${lang})`);
    await shot(page, 'application-sent', lang);
  }
  expect(answered(yes, ABEL), 'the answer did not go into the chat');
  // One says no: the page promises nothing that cannot come, and says the way out.
  const no = await applies(RUTH, { write: 'cancelled' });
  for (const lang of ['am', 'en']) {
    await page.goto(`${BASE}/${lang}/seller/${no}`);
    await main(page).getByText(WORDS[lang].reach.applicant).waitFor();
    await main(page).getByRole('link', { name: WORDS[lang].reach.openBot }).waitFor();
    expect(!(await main(page).getByText(WORDS[lang].applying.nextTelegram).count()), 'the page promises what cannot come');
    await looked(page, `an application that no news reaches (${lang})`);
    await shot(page, 'application', lang);
  }
  await telegramSends(RUTH, { text: '/start' });
  await page.goto(`${BASE}/am/seller/${no}`);
  await main(page).getByText(am.applying.nextTelegram).waitFor();
  console.log('11 whoever has only Telegram applies, is asked once by Telegram, and hears the answer there, or reads how');

  await telegramSends(HANNA, { text: '/start' });
  nothingElseWentWrong(refusals);
  console.log(`\n${BRAND} inside Telegram: done.`);
} finally {
  prepared(false);
  await browser.close();
}
