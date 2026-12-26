// The mail server a journey plays itself (D-122, D-128): the stand-in of the
// API's tests (tests/standins/smtp.py) on this machine, which takes mail only
// encrypted and signed in, keeps every email and sends none on. The API needs
// the same four TEST-ONLY settings (MARKX_EMAIL_ADDRESS, _SMTP_SERVER,
// _SMTP_PORT, _SMTP_PASSWORD). One worker pass (`deliver`) hands over what is
// waiting, as the worker does all day on a server.
import { spawn, spawnSync } from 'node:child_process';
import { mkdtempSync, readdirSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';

import { expect } from './phone.mjs';

const API = new URL('../../api/', import.meta.url);

export async function playMailServer() {
  const mailbox = Object.fromEntries(['ADDRESS', 'SMTP_SERVER', 'SMTP_PORT', 'SMTP_PASSWORD'].map((name) => {
    const value = process.env[`MARKX_EMAIL_${name}`];
    expect(value, `set MARKX_EMAIL_${name} to the test-only value the API was started with`);
    return [name, value];
  }));
  const folder = mkdtempSync(join(tmpdir(), 'markx-mail-'));
  const inbox = join(folder, 'taken');
  writeFileSync(join(folder, 'password'), mailbox.SMTP_PASSWORD);
  const server = spawn('uv', ['run', 'python', 'tests/standins/smtp.py', '--listen', `127.0.0.1:${mailbox.SMTP_PORT}`,
    '--address', mailbox.ADDRESS, '--password-file', join(folder, 'password'), '--certificate-dir', folder, '--mail-dir', inbox],
  { cwd: API, stdio: ['ignore', 'pipe', 'inherit'] });
  let said = '';
  await new Promise((resolve, reject) => {
    server.stdout.on('data', (chunk) => {
      said += chunk;
      if (said.includes('mail stand-in on')) resolve();
    });
    server.on('exit', (code) => reject(new Error(`the stand-in mail server stopped (${code}): ${said}`)));
    setTimeout(() => reject(new Error('the stand-in mail server did not start')), 60_000).unref();
  });
  const taken = () => {
    try {
      return readdirSync(inbox).filter((name) => name.endsWith('.eml')).sort();
    } catch {
      return []; // no email yet
    }
  };
  const read = (name) => {
    const script = [
      'import json, sys',
      'from email import message_from_bytes, policy',
      'm = message_from_bytes(open(sys.argv[1], "rb").read(), policy=policy.default)',
      'print(json.dumps({"to": str(m["To"]), "subject": str(m["Subject"]), "text": m.get_body(("plain",)).get_content(), "html": m.get_body(("html",)).get_content()}))',
    ].join('\n');
    const done = spawnSync('uv', ['run', 'python', '-c', script, join(inbox, name)], { cwd: API, encoding: 'utf8' });
    expect(done.status === 0, `the email could not be read: ${done.stderr.slice(-400)}`);
    const mail = JSON.parse(done.stdout);
    return { ...mail, link: mail.text.match(/http[^\s"<>]+#[0-9a-f]{64}/)?.[0] ?? null };
  };
  return {
    /** One worker pass; the emails it handed over. */
    deliver() {
      const before = new Set(taken());
      const worker = spawnSync('uv', ['run', 'python', '-m', 'markx.worker', '--once'], {
        cwd: API, encoding: 'utf8', env: { ...process.env, SSL_CERT_FILE: join(folder, 'certificate.pem') },
      });
      expect(worker.status === 0, `the worker pass failed: ${`${worker.stdout}${worker.stderr}`.slice(-600)}`);
      return taken().filter((name) => !before.has(name)).map(read);
    },
    stop() {
      server.removeAllListeners('exit');
      server.kill();
      rmSync(folder, { recursive: true, force: true });
    },
  };
}
