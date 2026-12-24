"""Post-deploy smoke test: python scripts/smoke_test.py https://<app>.up.railway.app

Signs up a throwaway account, signs in, adds an application due tomorrow,
checks it appears in the digest preview, then deletes the account. Uses one
sign-up email from the day's budget (the confirmation link goes unused).
While INVITE_ONLY is on it only checks that a sign-up without a code is
refused, and skips the account steps rather than spend an invite place.
Exits non-zero at the first failed step.
"""

import re
import secrets
import sys
from datetime import date, timedelta

import httpx

# The site sleeps when idle, and the first request waits while it wakes: the
# start script alone gives a sleeping database up to 90 s.
WAKE_SECONDS = 120
TIMEOUT_SECONDS = 15


def check(condition: bool, step: str) -> None:
    if not condition:
        print(f"FAIL: {step}")
        sys.exit(1)
    print(f"ok   {step}")


def main(base_url: str, client: httpx.Client | None = None) -> None:
    """`client` is for the tests; the script makes its own."""
    email = f"smoke-{secrets.token_hex(4)}@example.com"
    password = secrets.token_urlsafe(18)
    if client is None:
        client = httpx.Client(
            base_url=base_url.rstrip("/"), timeout=WAKE_SECONDS, follow_redirects=False
        )
    with client as c:
        r = c.get("/health")
        c.timeout = TIMEOUT_SECONDS  # awake now
        check(r.status_code == 200 and r.json() == {"status": "ok"}, "health")

        page = c.get("/")
        check(page.status_code == 200 and '<div id="root">' in page.text, "web app served")
        headers = page.headers
        check("default-src 'self'" in headers.get("content-security-policy", ""), "CSP header")
        if base_url.startswith("https://"):
            check("max-age" in headers.get("strict-transport-security", ""), "HSTS header")

        check('<script src="/theme.js"></script>' in page.text, "page loads the theme script")
        r = c.get("/theme.js")
        check(
            r.status_code == 200 and "javascript" in r.headers.get("content-type", ""),
            "theme script served as JavaScript",
        )
        found = re.search(r'src="(/assets/[^"]+\.js)"', page.text)
        bundle = found.group(1) if found else ""
        check(bool(bundle), "page references a bundled script")
        r = c.get(bundle)
        check(
            r.status_code == 200 and "immutable" in r.headers.get("cache-control", ""),
            "bundled assets cached as immutable",
        )

        r = c.get("/api/board")
        check(r.status_code == 200 and "items" in r.json(), "public board answers")
        r = c.post(
            "/api/check",
            json={"text": "Pay a registration fee of KSh 1,000 to till 123456 to book."},
            headers={"Origin": base_url.rstrip("/")},
        )
        check(r.status_code == 200 and r.json().get("verdict") == "flagged", "checker flags a fee")
        r = c.post("/api/board", json={}, headers={"Origin": base_url.rstrip("/")})
        check(r.status_code == 401, "posting needs an account")

        r = c.get("/api/rules")
        check(
            r.status_code == 200
            and "1. Coach, never apply." in r.text
            and "attachment" in r.headers.get("content-disposition", ""),
            "coaching rules download",
        )
        features = c.get("/api/meta").json()["features"]
        connector = features["connector"]
        r = c.get("/.well-known/oauth-protected-resource/mcp")
        if connector:
            resource = f"{base_url.rstrip('/')}/mcp"
            check(r.status_code == 200 and r.json()["resource"] == resource, "connector: discovery")
            r = c.post("/mcp", json={})
            check(
                r.status_code == 401 and "resource_metadata" in r.headers["www-authenticate"],
                "connector: /mcp asks for sign-in",
            )
        else:
            check(r.status_code == 404, "connector off: no discovery document")
            check(c.get("/mcp").status_code == 404, "connector off: no /mcp")
            check(c.get("/oauth/token").status_code == 404, "connector off: no OAuth")

        r = c.post("/api/auth/signup", json={"email": email, "password": password})
        if features.get("invite_only"):
            refused = f"invite-only: sign-up without a code refused ({r.status_code})"
            check(r.status_code == 403, refused)
            print("skip account steps: invite-only is on (they would spend an invite place)")
            print("SMOKE TEST PASSED")
            return
        check(r.status_code == 202, f"sign up ({r.status_code})")

        r = c.post("/api/auth/login", json={"email": email, "password": password})
        check(r.status_code == 200, f"sign in ({r.status_code})")
        me = c.get("/api/auth/me").json()
        check(me["email"] == email, "session works")
        # The handle is chosen after confirming the email; till then a placeholder.
        check(me["handle_chosen"] is False, "a new account has no public handle yet")
        c.headers["X-CSRF-Token"] = me["csrf_token"]

        try:
            tomorrow = (date.today() + timedelta(days=1)).isoformat()
            r = c.post(
                "/api/applications",
                json={
                    "role_title": "Smoke test role",
                    "company_name": "Smoke",
                    "deadline": tomorrow,
                },
            )
            check(r.status_code == 201, f"add application ({r.status_code})")

            preview = c.get("/api/account/digest-preview").json()
            titles = [item["role_title"] for item in preview["items"]]
            check("Smoke test role" in titles, "application shows in the digest preview")

            pack = c.get("/api/context-pack")
            check(
                pack.status_code == 200 and "- Smoke test role at Smoke" in pack.text,
                "context pack lists the application",
            )
            check(c.get("/api/connections").json() == [], "no apps connected")

            other = c.get("/api/applications/00000000-0000-0000-0000-000000000000")
            check(other.status_code == 404, "unknown application is 404")
        finally:
            r = c.request("DELETE", "/api/account", json={"confirm_handle": me["handle"]})
            check(r.status_code == 204, f"delete the smoke account ({r.status_code})")
        check(c.get("/api/auth/me").status_code == 401, "signed out after deletion")
    print("SMOKE TEST PASSED")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    try:
        main(sys.argv[1])
    except httpx.HTTPError as exc:
        print(f"FAIL: could not reach the site ({type(exc).__name__}: {exc})")
        sys.exit(1)
