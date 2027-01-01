"""A played Google (D-205): it hands out codes, and gives an answer about a person for one, as Google's
documents describe it. It refuses what Google refuses: a code twice, a wrong secret, a wrong address,
a proof (PKCE) that does not fit the question."""

from __future__ import annotations

import base64
import hashlib
import json
import time
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import parse_qsl, urlsplit

CLIENT_ID = "123456789012-played.apps.googleusercontent.com"
CLIENT_SECRET = "GOCSPX-played-secret"


def _part(said: dict[str, Any]) -> str:
    return base64.urlsafe_b64encode(json.dumps(said).encode()).decode().rstrip("=")


@dataclass
class Google:
    codes: dict[str, tuple[dict[str, str], dict[str, Any]]] = field(default_factory=dict)
    asked: int = 0
    # What is changed in the next answer, or the whole of it.
    other_claims: dict[str, Any] = field(default_factory=dict)
    answer: tuple[int, bytes] | Exception | None = None

    def choose(self, address: str, email: str, **claims: Any) -> dict[str, str]:
        """The person is on Google's page and chooses this account there: what stands behind
        `/google` when the browser is back."""
        where = urlsplit(address)
        assert (where.scheme, where.netloc, where.path) == (
            "https", "accounts.google.com", "/o/oauth2/v2/auth",
        )  # fmt: skip
        question = dict(parse_qsl(where.query))
        assert question["response_type"] == "code"
        assert question["code_challenge_method"] == "S256"
        assert question["scope"] == "openid email profile"
        code = f"4/{len(self.codes)}-{email}"
        who = {"sub": f"sub-of-{email.lower()}", "email": email, "email_verified": True, **claims}
        self.codes[code] = (question, who)
        return {"state": question["state"], "code": code}

    def __call__(self, url: str, fields: dict[str, str], timeout: float) -> tuple[int, bytes]:
        self.asked += 1
        assert url == "https://oauth2.googleapis.com/token"
        assert timeout <= 10
        if isinstance(self.answer, Exception):
            raise self.answer
        if self.answer is not None:
            return self.answer
        if fields["client_secret"] != CLIENT_SECRET or fields["client_id"] != CLIENT_ID:
            return 401, b'{"error": "invalid_client"}'
        question, who = self.codes.pop(fields["code"], ({}, {}))
        proof = hashlib.sha256(fields["code_verifier"].encode()).digest()
        if (
            not question
            or fields["grant_type"] != "authorization_code"
            or fields["redirect_uri"] != question["redirect_uri"]
            or base64.urlsafe_b64encode(proof).decode().rstrip("=") != question["code_challenge"]
        ):
            return 400, b'{"error": "invalid_grant"}'
        now = int(time.time())
        said = {
            "iss": "https://accounts.google.com", "aud": CLIENT_ID, "azp": CLIENT_ID,
            "iat": now, "exp": now + 3600, "nonce": question["nonce"], **who, **self.other_claims,
        }  # fmt: skip
        token = f"{_part({'alg': 'RS256'})}.{_part(said)}.not-looked-at"
        return 200, json.dumps({"access_token": "unused", "id_token": token}).encode()
