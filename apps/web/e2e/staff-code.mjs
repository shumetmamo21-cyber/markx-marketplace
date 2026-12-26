// The codes of an authenticator app, for the journeys that sign in to the
// staff area. MarkX takes each code once, and five refusals from one address
// in a quarter of an hour lock the account there (P-101-4). All journeys sign
// in as the same demo administrator, one after the other: a quick machine
// runs several within the same half minute. So a code that a journey before
// this one has used is not tried again: this one waits for the next.
import { createHash, createHmac } from 'node:crypto';
import { readFileSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';

const STEP = 30_000;

/** RFC 6238: the six-digit code of a base-32 secret; `later`: of so many
 * steps of 30 seconds further on. */
export function totp(secret, later = 0) {
  const alphabet = 'ABCDEFGHIJKLMNOPQRSTUVWXYZ234567';
  const bits = [...secret.replace(/=+$/, '').toUpperCase()].map((c) => alphabet.indexOf(c).toString(2).padStart(5, '0')).join('');
  const key = Buffer.from(bits.match(/.{8}/g).map((b) => parseInt(b, 2)));
  const counter = Buffer.alloc(8);
  counter.writeBigUInt64BE(BigInt(Math.floor(Date.now() / STEP) + later));
  const mac = createHmac('sha1', key).update(counter).digest();
  const offset = mac[mac.length - 1] & 0xf;
  return ((mac.readUInt32BE(offset) & 0x7fffffff) % 1_000_000).toString().padStart(6, '0');
}

/** A code of this secret that no journey on this machine has used yet. */
export async function unusedCode(secret) {
  // Beside the journeys, under a name that says nothing about the secret.
  const note = join(tmpdir(), `markx-journeys-code-${createHash('sha256').update(secret).digest('hex').slice(0, 16)}`);
  let used = 0;
  try {
    used = Number(readFileSync(note, 'utf8')) || 0;
  } catch {
    // The first one.
  }
  const free = (used + 1) * STEP + 500;
  if (Date.now() < free) await new Promise((go) => setTimeout(go, free - Date.now()));
  writeFileSync(note, String(Math.floor(Date.now() / STEP)));
  return totp(secret);
}
