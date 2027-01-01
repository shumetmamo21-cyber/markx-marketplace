// A played Google for the journey of signing in with it (D-205): a page on this computer on which one
// chooses an account, and the address at which MarkX changes the code for an answer. It looks at what
// the real one looks at: the secret, the address to come back to, the proof (PKCE), and each code once.
import { createHash, randomBytes } from 'node:crypto';
import { createServer } from 'node:http';

export const CLIENT_ID = '123456789012-played.apps.googleusercontent.com';
export const CLIENT_SECRET = 'GOCSPX-played-secret';
export const PORT = 8899;

const part = (said) => Buffer.from(JSON.stringify(said)).toString('base64url');
const html = (text) => text.replace(/[&<>"]/g, (sign) => `&#${sign.charCodeAt(0)};`);

/** `people`: who has an account there: `{ email, name, hd? }`. */
export async function playGoogle(people, port = PORT) {
  const codes = new Map();
  const asked = [];
  const server = createServer(async (request, response) => {
    const url = new URL(request.url, `http://127.0.0.1:${port}`);
    if (url.pathname === '/auth') {
      const q = Object.fromEntries(url.searchParams);
      asked.push(q);
      const back = (more) => `${q.redirect_uri}?${new URLSearchParams({ state: q.state, ...more })}`;
      const links = people.map((who) => {
        const code = randomBytes(12).toString('hex');
        codes.set(code, { q, who });
        return `<p><a href="${html(back({ code }))}">${html(who.email)}</a></p>`;
      });
      response.setHeader('content-type', 'text/html; charset=utf-8');
      return response.end(`<!doctype html><meta name="viewport" content="width=device-width"><title>Played Google</title><h1>Choose an account</h1>${links.join('')}<p><a href="${html(back({ error: 'access_denied' }))}">Cancel</a></p>`);
    }
    let body = '';
    for await (const piece of request) body += piece;
    const f = Object.fromEntries(new URLSearchParams(body));
    const one = codes.get(f.code);
    codes.delete(f.code);
    const proof = createHash('sha256').update(f.code_verifier ?? '').digest('base64url');
    const good = one && f.client_id === CLIENT_ID && f.client_secret === CLIENT_SECRET && f.redirect_uri === one.q.redirect_uri && proof === one.q.code_challenge;
    response.statusCode = good ? 200 : 400;
    response.setHeader('content-type', 'application/json');
    if (!good) return response.end('{"error":"invalid_grant"}');
    const now = Math.floor(Date.now() / 1000);
    const { email, name, hd } = one.who;
    const said = { iss: 'https://accounts.google.com', aud: CLIENT_ID, azp: CLIENT_ID, iat: now, exp: now + 3600, nonce: one.q.nonce, sub: createHash('sha256').update(email).digest('hex').slice(0, 21), email, email_verified: true, name, ...(hd ? { hd } : {}) };
    response.end(JSON.stringify({ access_token: 'unused', id_token: `${part({ alg: 'RS256' })}.${part(said)}.unused` }));
  });
  // On every address: in the journeys on GitHub the API asks from its container.
  await new Promise((ready, no) => server.once('error', no).listen(port, '0.0.0.0', ready));
  return { asked, close: () => new Promise((ready) => { server.closeAllConnections(); server.close(ready); }) };
}
