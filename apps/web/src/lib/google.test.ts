import { describe, expect, it } from "vitest";

import en from "../../messages/en.json";
import { googleWorksIn, safeGoogleAddress, whyNot } from "./google";

// D-205: the button stands only where Google opens its page. What these browsers write about themselves
// was read on 1 January 2027; the two marks that every small browser has are "; wv)" and a missing "Safari/".
const SMALL = [
  "Mozilla/5.0 (Linux; Android 13; TECNO BG6 Build/TP1A; wv) AppleWebKit/537.36 (KHTML, like Gecko) Version/4.0 Chrome/120.0.0.0 Mobile Safari/537.36",
  "Mozilla/5.0 (Linux; Android 12; itel A661L; wv) AppleWebKit/537.36 (KHTML, like Gecko) Version/4.0 Chrome/119.0 Mobile Safari/537.36 trill_2023206040 BytedanceWebview/d8a21c6",
  "Mozilla/5.0 (iPhone; CPU iPhone OS 17_1 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Mobile/15E148 [FBAN/FBIOS;FBAV/443.0]",
  "Mozilla/5.0 (iPhone; CPU iPhone OS 17_1 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Mobile/15E148 Instagram 309.0",
  "Mozilla/5.0 (iPhone; CPU iPhone OS 17_1 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Mobile/15E148",
  "Mozilla/5.0 (Linux; Android 14) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0 Mobile Safari/537.36 Telegram-Android/11.2",
];
const WHOLE = [
  "Mozilla/5.0 (Linux; Android 10; K) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Mobile Safari/537.36",
  "Mozilla/5.0 (iPhone; CPU iPhone OS 18_1 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.1 Mobile/15E148 Safari/604.1",
  "Mozilla/5.0 (iPhone; CPU iPhone OS 18_1 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) CriOS/131.0 Mobile/15E148 Safari/604.1",
  "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
  "Mozilla/5.0 (X11; Linux x86_64; rv:133.0) Gecko/20100101 Firefox/133.0",
  "Mozilla/5.0 (Linux; Android 13; SAMSUNG SM-A145F) AppleWebKit/537.36 (KHTML, like Gecko) SamsungBrowser/23.0 Chrome/115.0.0.0 Mobile Safari/537.36",
];

describe("signing in with Google", () => {
  it("is not offered in the small browsers inside other apps, and is in every whole one", () => {
    for (const agent of SMALL) expect(googleWorksIn(agent), agent).toBe(false);
    for (const agent of WHOLE) expect(googleWorksIn(agent), agent).toBe(true);
  });

  it("leads to Google's own page and nowhere else", () => {
    expect(safeGoogleAddress("https://accounts.google.com/o/oauth2/v2/auth?x=1", "markx.example")).toBe("https://accounts.google.com/o/oauth2/v2/auth?x=1");
    for (const bad of ["http://accounts.google.com/", "https://accounts.google.com.example.com/", "https://example.com/", "javascript:alert(1)", "", "http://127.0.0.1:8899/auth"]) expect(safeGoogleAddress(bad, "markx.example"), bad).toBeNull();
    // A laptop's own site may go to a Google that is played beside it.
    expect(safeGoogleAddress("http://127.0.0.1:8899/auth", "localhost")).toBe("http://127.0.0.1:8899/auth");
  });

  it("has words for every reason that the API gives", () => {
    for (const why of ["stopped", "away", "expired", "no_address", "staff", "blocked", "other_google", "in_use", "recently_recovered", "signed_out"]) {
      expect(whyNot(en.google, why), why).toBe((en.google as Record<string, string>)[`why_${why}`]);
      expect(whyNot(en.google, why), why).toMatch(/\S{3}/);
    }
  });
});
