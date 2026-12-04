"""Create or refresh the judge accounts on a hosted environment.

Run from `backend/` against the environment you mean to change:

    python -m app.tools.judge_accounts            # dry run: validates and prints the plan
    python -m app.tools.judge_accounts --yes      # applies it

Every value comes from environment variables, never from the command line or the repository.
Passwords are not printed or logged. The script is safe to run again: existing accounts keep
their data, and their password is reset to the value now in the environment.

What it does, in order:
  1. Creates each account in Supabase Auth with a confirmed email (Auth admin API).
  2. Signs in through the backend, finishes the profile (the normal onboarding call).
  3. Refuses to continue unless the backend reports SMS **simulation** mode, then verifies a
     fictional mobile number for the two user accounts through the simulated inbox.
  4. Makes the two users contacts of each other and leaves a short fictional conversation.
  5. Sets the administrator role in `public.profiles` (the only direct database write).

Required variables:
  API_BASE_URL, SUPABASE_URL, SUPABASE_SERVICE_ROLE_KEY, DATABASE_URL,
  JUDGE_USER1_EMAIL, JUDGE_USER1_PASSWORD, JUDGE_USER2_EMAIL, JUDGE_USER2_PASSWORD,
  JUDGE_ADMIN_EMAIL, JUDGE_ADMIN_PASSWORD
Optional: JUDGE_USER1_MOBILE, JUDGE_USER2_MOBILE (fictional, E.164).
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import re
import sys
import uuid
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Protocol
from urllib.parse import urlparse

import httpx

MIN_PASSWORD_LENGTH = 12
# Passwords that are published in this repository. They must never guard a public site.
PUBLISHED_PASSWORDS = frozenset({"dev-password-only", "correct-horse-7"})
LOCAL_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})
EMAIL_PATTERN = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
DEFAULT_MOBILES = {"user1": "+12025550111", "user2": "+12025550112"}
WELCOME_MESSAGES = (
    ("user1", "Kumusta! Welcome to Chikka Reborn. This is a fictional demo conversation."),
    ("user2", "Hello! Try the SMS page next: everything there is simulated."),
)


class SeedError(Exception):
    """A step failed. The message never contains a password, token or key."""


class ConfigError(SeedError):
    def __init__(self, problems: Sequence[str]) -> None:
        super().__init__("; ".join(problems))
        self.problems = list(problems)


@dataclass(frozen=True)
class Account:
    key: str  # user1, user2 or admin
    email: str
    password: str = ""
    display_name: str = ""
    username: str = ""
    mobile: str | None = None

    def __repr__(self) -> str:  # keeps the password out of tracebacks and logs
        return f"Account(key={self.key!r}, email={mask_email(self.email)!r})"


@dataclass(frozen=True)
class Config:
    api_base_url: str
    supabase_url: str
    service_role_key: str
    database_url: str
    user1: Account
    user2: Account
    admin: Account

    @property
    def accounts(self) -> tuple[Account, Account, Account]:
        return (self.user1, self.user2, self.admin)


def mask_email(email: str) -> str:
    name, _, domain = email.partition("@")
    return f"{name[:1]}***@{domain}" if domain else "***"


def load_config(env: Mapping[str, str]) -> Config:
    problems: list[str] = []

    def need(name: str) -> str:
        value = env.get(name, "").strip()
        if not value:
            problems.append(f"{name} is not set")
        return value

    api = need("API_BASE_URL").rstrip("/")
    supabase = need("SUPABASE_URL").rstrip("/")
    service_key = need("SUPABASE_SERVICE_ROLE_KEY")
    database_url = need("DATABASE_URL")
    if api:
        parsed = urlparse(api)
        if parsed.scheme != "https" and parsed.hostname not in LOCAL_HOSTS:
            problems.append("API_BASE_URL must be https (http is allowed only for localhost)")

    defaults = {
        "user1": ("Judge One", "judge_one"),
        "user2": ("Judge Two", "judge_two"),
        "admin": ("Judge Admin", "judge_admin"),
    }
    accounts: dict[str, Account] = {}
    for key, (display_name, username) in defaults.items():
        prefix = f"JUDGE_{key.upper()}"
        email = need(f"{prefix}_EMAIL").lower()
        password = need(f"{prefix}_PASSWORD")
        if email and not EMAIL_PATTERN.match(email):
            problems.append(f"{prefix}_EMAIL is not an email address")
        if password:
            if len(password) < MIN_PASSWORD_LENGTH:
                problems.append(
                    f"{prefix}_PASSWORD must be at least {MIN_PASSWORD_LENGTH} characters"
                )
            if password.lower() in PUBLISHED_PASSWORDS:
                problems.append(f"{prefix}_PASSWORD is a published development password")
        mobile = env.get(f"{prefix}_MOBILE", "").strip() or DEFAULT_MOBILES.get(key)
        if mobile and not re.fullmatch(r"\+[1-9]\d{7,14}", mobile):
            problems.append(f"{prefix}_MOBILE must be E.164, for example +12025550111")
        accounts[key] = Account(
            key=key,
            email=email,
            password=password,
            display_name=display_name,
            username=username,
            mobile=mobile if key != "admin" else None,
        )

    emails = [a.email for a in accounts.values() if a.email]
    if len(set(emails)) != len(emails):
        problems.append("the three judge emails must be different")
    passwords = [a.password for a in accounts.values() if a.password]
    if len(set(passwords)) != len(passwords):
        problems.append("the three judge passwords must be different")
    if problems:
        raise ConfigError(problems)
    return Config(
        api_base_url=api,
        supabase_url=supabase,
        service_role_key=service_key,
        database_url=database_url,
        user1=accounts["user1"],
        user2=accounts["user2"],
        admin=accounts["admin"],
    )


class AuthAdmin(Protocol):
    def ensure_user(self, email: str, password: str, display_name: str) -> str:
        """Create a confirmed user, or reset the password of the existing one. Returns its id."""


class SupabaseAuthAdmin:
    """The Supabase Auth admin API (service-role key, backend and operator use only)."""

    def __init__(
        self, base_url: str, service_role_key: str, client: httpx.Client | None = None
    ) -> None:
        self._base = base_url.rstrip("/") + "/auth/v1/admin/users"
        self._headers = {"apikey": service_role_key, "Authorization": f"Bearer {service_role_key}"}
        self._client = client or httpx.Client(timeout=30)

    def ensure_user(self, email: str, password: str, display_name: str) -> str:
        created = self._client.post(
            self._base,
            headers=self._headers,
            json={
                "email": email,
                "password": password,
                "email_confirm": True,
                "user_metadata": {"display_name": display_name},
            },
        )
        if created.status_code in (200, 201):
            return str(created.json()["id"])
        if created.status_code == 422 and _error_code(created) == "email_exists":
            user_id = self._find(email)
            updated = self._client.put(
                f"{self._base}/{user_id}",
                headers=self._headers,
                json={"password": password, "email_confirm": True},
            )
            if updated.status_code != 200:
                raise SeedError(
                    f"Supabase would not update {mask_email(email)} (HTTP {updated.status_code})"
                )
            return user_id
        raise SeedError(
            f"Supabase would not create {mask_email(email)} "
            f"(HTTP {created.status_code}, {_error_code(created)})"
        )

    def _find(self, email: str) -> str:
        page = 1
        while True:
            response = self._client.get(
                self._base, headers=self._headers, params={"page": page, "per_page": 200}
            )
            if response.status_code != 200:
                raise SeedError(f"Supabase would not list users (HTTP {response.status_code})")
            users = response.json().get("users", [])
            for user in users:
                if str(user.get("email", "")).lower() == email.lower():
                    return str(user["id"])
            if len(users) < 200:
                raise SeedError(f"{mask_email(email)} exists but was not found in the user list")
            page += 1


def _error_code(response: httpx.Response) -> str:
    try:
        return str(response.json().get("error_code", "unknown"))
    except ValueError:
        return "unknown"


def promote_to_admin(database_url: str, user_id: str) -> None:
    """The only direct database write: the role column is backend-only by design."""
    asyncio.run(_promote(database_url, user_id))


async def _promote(database_url: str, user_id: str) -> None:
    try:
        import asyncpg  # type: ignore[import-untyped]  # asyncpg ships no type stubs
    except ModuleNotFoundError as error:
        raise SeedError(
            "asyncpg is not installed. Run this with the backend virtual environment: "
            "backend/.venv/Scripts/python.exe -m app.tools.judge_accounts"
        ) from error
    dsn = re.sub(r"^postgresql\+asyncpg://", "postgresql://", database_url)
    connection = await asyncpg.connect(dsn, statement_cache_size=0)
    try:
        result = await connection.execute(
            "update public.profiles set role = 'admin' where id = $1::uuid", uuid.UUID(user_id)
        )
    finally:
        await connection.close()
    if result != "UPDATE 1":
        raise SeedError("the administrator profile row was not found")


def _data(response: httpx.Response, step: str) -> Any:
    if response.status_code >= 300:
        code = ""
        with contextlib.suppress(ValueError, AttributeError):
            code = str(response.json().get("error", {}).get("code", ""))
        raise SeedError(f"{step} failed (HTTP {response.status_code} {code})".strip())
    return response.json().get("data")


def _bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def seed_judge_accounts(
    config: Config,
    *,
    api: httpx.Client,
    auth_admin: AuthAdmin,
    promote_admin: Callable[[str], None],
    say: Callable[[str], None] = print,
) -> None:
    ids: dict[str, str] = {}
    tokens: dict[str, str] = {}

    for account in config.accounts:
        auth_admin.ensure_user(account.email, account.password, account.display_name)
        say(f"auth user ready: {account.key} ({mask_email(account.email)})")

    for account in config.accounts:
        login = _data(
            api.post(
                "/api/v1/auth/login",
                json={"email": account.email, "password": account.password},
            ),
            f"sign-in for {account.key}",
        )
        tokens[account.key] = str(login["access_token"])
        headers = _bearer(tokens[account.key])
        me = _data(api.get("/api/v1/users/me", headers=headers), "profile read")
        if not me.get("username"):
            _data(
                api.post(
                    "/api/v1/users/me/onboarding",
                    headers=_bearer(tokens[account.key]),
                    json={
                        "username": account.username,
                        "display_name": account.display_name,
                        "country_code": "PH",
                        "language": "en",
                        "time_zone": "Asia/Manila",
                        "ui_mode": "modern",
                    },
                ),
                f"profile setup for {account.key}",
            )
            me = _data(
                api.get("/api/v1/users/me", headers=_bearer(tokens[account.key])), "profile read"
            )
            say(f"profile set up: {account.key}")
        ids[account.key] = str(me["id"])
        if account.mobile and not me.get("phone"):
            # Only now, and only if the backend says it is simulating: a live backend would
            # text the verification code to a real handset.
            status = _data(
                api.get("/api/v1/sms/status", headers=_bearer(tokens[account.key])), "SMS status"
            )
            if not status.get("is_simulated"):
                raise SeedError(
                    "the backend is not in SMS simulation mode. "
                    "Set SMS_PROVIDER_MODE=mock for the judge environment. Nothing was texted."
                )
            _verify_mobile(api, tokens[account.key], account.mobile)
            say(f"simulated mobile verified: {account.key}")

    promote_admin(ids["admin"])
    say("administrator role set: admin")

    _connect(api, tokens, ids)
    say("user1 and user2 are contacts")
    _leave_conversation(api, tokens, ids)


def _verify_mobile(api: httpx.Client, token: str, mobile: str) -> None:
    headers = _bearer(token)
    started = api.post("/api/v1/users/me/phone", headers=headers, json={"phone_number": mobile})
    _data(started, "sending the verification code")
    inbox = _data(api.get("/api/v1/users/me/phone/simulated-inbox", headers=headers), "inbox")
    match = re.search(r"\b(\d{6})\b", str(inbox[0]["body"])) if inbox else None
    if match is None:
        raise SeedError("the simulated inbox held no 6-digit code")
    _data(
        api.post(
            "/api/v1/users/me/phone/verify",
            headers=headers,
            json={"phone_number": mobile, "code": match.group(1)},
        ),
        "mobile verification",
    )


def _connect(api: httpx.Client, tokens: dict[str, str], ids: dict[str, str]) -> None:
    # A refusal here means they are already contacts or a request is pending. The conversation
    # step below is the real check, so the answer is not inspected.
    api.post(
        "/api/v1/contacts/requests",
        headers=_bearer(tokens["user1"]),
        json={"user_id": ids["user2"], "note": None},
    )
    incoming = _data(
        api.get(
            "/api/v1/contacts/requests",
            headers=_bearer(tokens["user2"]),
            params={"direction": "incoming", "page": 1, "page_size": 50},
        ),
        "request list",
    )
    for item in incoming:
        if str(item["person"]["user_id"]) == ids["user1"]:
            _data(
                api.post(
                    f"/api/v1/contacts/requests/{item['id']}/accept",
                    headers=_bearer(tokens["user2"]),
                    json={},
                ),
                "accepting the contact request",
            )
            break


def _leave_conversation(api: httpx.Client, tokens: dict[str, str], ids: dict[str, str]) -> None:
    created = _data(
        api.post(
            "/api/v1/conversations",
            headers=_bearer(tokens["user1"]),
            json={"user_id": ids["user2"]},
        ),
        "starting the conversation (are the two users contacts?)",
    )
    conversation_id = str(created["id"])
    history = _data(
        api.get(
            f"/api/v1/conversations/{conversation_id}/messages", headers=_bearer(tokens["user1"])
        ),
        "message list",
    )
    if history.get("messages"):
        return
    for index, (sender, body) in enumerate(WELCOME_MESSAGES):
        _data(
            api.post(
                f"/api/v1/conversations/{conversation_id}/messages",
                headers=_bearer(tokens[sender]),
                json={
                    "client_message_id": str(
                        uuid.uuid5(uuid.NAMESPACE_URL, f"judge-seed/{conversation_id}/{index}")
                    ),
                    "body": body,
                },
            ),
            "posting a welcome message",
        )


def main(argv: Sequence[str] | None = None, env: Mapping[str, str] | None = None) -> int:
    import os

    parser = argparse.ArgumentParser(description="Create or refresh the judge accounts.")
    parser.add_argument("--yes", action="store_true", help="apply the changes (default: dry run)")
    args = parser.parse_args(argv)
    try:
        config = load_config(env if env is not None else os.environ)
    except ConfigError as error:
        print("Cannot continue:", file=sys.stderr)
        for problem in error.problems:
            print(f"  - {problem}", file=sys.stderr)
        return 2

    print(f"Backend:  {config.api_base_url}")
    print(f"Supabase: {urlparse(config.supabase_url).hostname}")
    for account in config.accounts:
        print(f"Account:  {account.key:<6} {mask_email(account.email)}")
    if not args.yes:
        print("Dry run. Nothing was changed. Re-run with --yes to apply.")
        return 0

    try:
        with httpx.Client(base_url=config.api_base_url, timeout=60) as api:
            seed_judge_accounts(
                config,
                api=api,
                auth_admin=SupabaseAuthAdmin(config.supabase_url, config.service_role_key),
                promote_admin=lambda user_id: promote_to_admin(config.database_url, user_id),
            )
    except SeedError as error:
        print(f"Stopped: {error}", file=sys.stderr)
        return 1
    print("Done. Judge accounts are ready. Keep the passwords out of the repository.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
