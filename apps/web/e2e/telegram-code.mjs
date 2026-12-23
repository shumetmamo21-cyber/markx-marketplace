// The code MarkX's bot shows, and typing it on the page where the step began
// (F-25, D-130). For the journeys that play Telegram.

/** The six digits in the bot's answer, checked: said never to be given away,
 * copied with one tap. */
export function codeOf(answer) {
  const match = /^([0-9]{6})\n\n/.exec(answer?.text ?? '');
  if (!match) throw new Error(`the bot showed no code: ${JSON.stringify(answer)}`);
  if (!/Never give it to anyone/.test(answer.text) || !/ለማንም በፍጹም አይስጡት/.test(answer.text)) throw new Error(`the bot does not say to keep the code: ${answer.text}`);
  if (answer.reply_markup?.inline_keyboard?.[0]?.[0]?.copy_text?.text !== match[1]) throw new Error(`no button copies the code: ${JSON.stringify(answer.reply_markup)}`);
  return match[1];
}

/** Types the code into the field of `box` and sends it. */
export async function typeCode(box, code) {
  const field = box.locator('input[name=code]');
  await field.waitFor({ timeout: 15_000 });
  await field.fill(code);
  await box.locator('form:has(input[name=code]) button[type=submit]').click();
}

export const signInBox = (page) => page.locator('section[data-telegram-sign-in=code]');
