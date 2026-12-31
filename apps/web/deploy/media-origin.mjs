// The address of the pictures, written into the security policy when the web server starts (D-194).
//
// Next.js writes the headers of next.config.ts into the build. The production image is one for every
// server, and where the pictures lie differs from server to server: so the build has a mark at that place,
// and this puts the server's own address there, in every answer that has the header, letter for letter as
// if it had been built in. Without an address (a laptop) the mark goes, with the space before it.
import { ServerResponse } from "node:http";

/** What the image's build has in place of the address: a name that can never be a place on the internet. */
export const MARK = "https://media-origin-of-this-server.invalid";

/** The header as this server sends it. */
export function withMediaOrigin(value, origin) {
  if (typeof value === "string") return value.replaceAll(` ${MARK}`, origin ? ` ${origin}` : "");
  return Array.isArray(value) ? value.map((one) => withMediaOrigin(one, origin)) : value;
}

/** From now on, every answer of this process. Whatever sets a header ends in one of these three. */
export function writeMediaOrigin(origin, answers = ServerResponse.prototype) {
  const { setHeader, appendHeader, writeHead } = answers;
  answers.setHeader = function set(name, value) {
    return setHeader.call(this, name, withMediaOrigin(value, origin));
  };
  answers.appendHeader = function append(name, value) {
    return appendHeader.call(this, name, withMediaOrigin(value, origin));
  };
  answers.writeHead = function head(status, ...more) {
    return writeHead.call(this, status, ...more.map((one) => {
      if (Array.isArray(one)) return withMediaOrigin(one, origin);
      return one && typeof one === "object" ? Object.fromEntries(Object.entries(one).map(([name, value]) => [name, withMediaOrigin(value, origin)])) : one;
    }));
  };
}
