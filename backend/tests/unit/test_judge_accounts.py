"""Judge account seeder: configuration rules, Supabase admin calls, and the simulation guard."""

import json
from collections.abc import Callable
from typing import Any

import httpx
import pytest

from app.tools.judge_accounts import (
    Config,
    ConfigError,
    SeedError,
    SupabaseAuthAdmin,
    load_config,
    main,
    mask_email,
    seed_judge_accounts,
)

# Fictional values for tests only.
GOOD_ENV = {
    "API_BASE_URL": "https://api.example.test/",
    "SUPABASE_URL": "https://project.example.test",
    "SUPABASE_SERVICE_ROLE_KEY": "test-service-key",
    "DATABASE_URL": "postgresql+asyncpg://user:pw@db.example.test:5432/postgres",
    "JUDGE_USER1_EMAIL": "one@example.test",
    "JUDGE_USER1_PASSWORD": "Alpha-Judge-Pass-1",
    "JUDGE_USER2_EMAIL": "two@example.test",
    "JUDGE_USER2_PASSWORD": "Bravo-Judge-Pass-2",
    "JUDGE_ADMIN_EMAIL": "admin@example.test",
    "JUDGE_ADMIN_PASSWORD": "Charlie-Judge-Pass-3",
}


def problems_for(**changes: str | None) -> list[str]:
    env = {**GOOD_ENV}
    for key, value in changes.items():
        if value is None:
            env.pop(key, None)
        else:
            env[key] = value
    with pytest.raises(ConfigError) as caught:
        load_config(env)
    return caught.value.problems


def test_valid_environment_loads_with_defaults() -> None:
    config = load_config(GOOD_ENV)
    assert config.api_base_url == "https://api.example.test"
    assert config.user1.mobile == "+12025550111"
    assert config.admin.mobile is None
    assert [a.key for a in config.accounts] == ["user1", "user2", "admin"]


def test_missing_values_are_all_reported_by_name_only() -> None:
    problems = problems_for(JUDGE_USER1_PASSWORD=None, SUPABASE_SERVICE_ROLE_KEY=None)
    assert "JUDGE_USER1_PASSWORD is not set" in problems
    assert "SUPABASE_SERVICE_ROLE_KEY is not set" in problems


@pytest.mark.parametrize("password", ["short", "dev-password-only", "Correct-Horse-7"])
def test_weak_or_published_passwords_are_refused(password: str) -> None:
    problems = problems_for(JUDGE_USER2_PASSWORD=password)
    assert any(p.startswith("JUDGE_USER2_PASSWORD") for p in problems)
    assert not any(password in p for p in problems if len(password) > 5)


def test_duplicate_emails_and_passwords_are_refused() -> None:
    assert "the three judge emails must be different" in problems_for(
        JUDGE_USER2_EMAIL="one@example.test"
    )
    assert "the three judge passwords must be different" in problems_for(
        JUDGE_USER2_PASSWORD="Alpha-Judge-Pass-1"
    )


def test_plain_http_is_refused_except_for_localhost() -> None:
    assert any("https" in p for p in problems_for(API_BASE_URL="http://api.example.test"))
    assert load_config({**GOOD_ENV, "API_BASE_URL": "http://localhost:8000"}).api_base_url


def test_mobile_must_be_e164() -> None:
    assert any("JUDGE_USER1_MOBILE" in p for p in problems_for(JUDGE_USER1_MOBILE="0917 000 0101"))


def test_account_repr_hides_password() -> None:
    config = load_config(GOOD_ENV)
    assert "Alpha-Judge-Pass-1" not in repr(config.user1)
    assert "Alpha-Judge-Pass-1" not in repr(config)
    assert mask_email("one@example.test") == "o***@example.test"


def test_dry_run_prints_the_plan_but_no_secret(capsys: pytest.CaptureFixture[str]) -> None:
    assert main([], env=GOOD_ENV) == 0
    output = capsys.readouterr().out
    assert "Dry run" in output
    for secret in ("Alpha-Judge-Pass-1", "test-service-key", "pw@db"):
        assert secret not in output
    assert "one@example.test" not in output  # emails are masked too


def test_invalid_configuration_exits_2(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["--yes"], env={}) == 2
    assert "API_BASE_URL is not set" in capsys.readouterr().err


# -- Supabase admin API ------------------------------------------------------------------


def auth_admin(handler: Callable[[httpx.Request], httpx.Response]) -> SupabaseAuthAdmin:
    client = httpx.Client(transport=httpx.MockTransport(handler))
    return SupabaseAuthAdmin("https://project.example.test", "test-service-key", client)


def test_creates_a_confirmed_user_with_the_service_key() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={"id": "11111111-1111-1111-1111-111111111111"})

    user_id = auth_admin(handler).ensure_user("one@example.test", "Alpha-Judge-Pass-1", "Judge One")
    assert user_id == "11111111-1111-1111-1111-111111111111"
    request = seen[0]
    assert request.url.path == "/auth/v1/admin/users"
    assert request.headers["apikey"] == "test-service-key"
    body = json.loads(request.content)
    assert body["email_confirm"] is True and body["email"] == "one@example.test"


def test_existing_user_is_found_on_a_later_page_and_gets_the_new_password() -> None:
    calls: list[tuple[str, str]] = []
    other = [{"id": f"id-{n}", "email": f"u{n}@example.test"} for n in range(200)]

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append((request.method, request.url.path))
        if request.method == "POST":
            return httpx.Response(422, json={"error_code": "email_exists"})
        if request.method == "GET":
            page = request.url.params["page"]
            users = other if page == "1" else [{"id": "found-id", "email": "ONE@example.test"}]
            return httpx.Response(200, json={"users": users})
        assert json.loads(request.content) == {
            "password": "Alpha-Judge-Pass-1",
            "email_confirm": True,
        }
        return httpx.Response(200, json={"id": "found-id"})

    user_id = auth_admin(handler).ensure_user("one@example.test", "Alpha-Judge-Pass-1", "Judge One")
    assert user_id == "found-id"
    assert calls[-1] == ("PUT", "/auth/v1/admin/users/found-id")


def test_other_supabase_refusals_stop_without_leaking_values() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, json={"error_code": "bad_jwt", "msg": "secret detail"})

    with pytest.raises(SeedError) as caught:
        auth_admin(handler).ensure_user("one@example.test", "Alpha-Judge-Pass-1", "Judge One")
    message = str(caught.value)
    assert "HTTP 401" in message and "bad_jwt" in message
    assert "Alpha-Judge-Pass-1" not in message and "one@example.test" not in message


# -- the simulation guard ----------------------------------------------------------------


class FakeAuthAdmin:
    def ensure_user(self, email: str, password: str, display_name: str) -> str:
        return "00000000-0000-0000-0000-000000000000"


def test_a_live_backend_is_refused_before_any_verification_code_is_requested() -> None:
    paths: list[str] = []
    config: Config = load_config(GOOD_ENV)

    def handler(request: httpx.Request) -> httpx.Response:
        paths.append(request.url.path)
        data: dict[str, Any]
        if request.url.path == "/api/v1/auth/login":
            data = {"access_token": "t"}
        elif request.url.path == "/api/v1/users/me":
            data = {"id": "00000000-0000-0000-0000-000000000001", "username": "x", "phone": None}
        elif request.url.path == "/api/v1/sms/status":
            data = {"mode": "live", "is_simulated": False}
        else:
            return httpx.Response(500)
        return httpx.Response(200, json={"data": data})

    api = httpx.Client(base_url="https://api.example.test", transport=httpx.MockTransport(handler))
    promoted: list[str] = []
    with pytest.raises(SeedError, match="not in SMS simulation mode"):
        seed_judge_accounts(
            config,
            api=api,
            auth_admin=FakeAuthAdmin(),
            promote_admin=promoted.append,
            say=lambda _: None,
        )
    assert "/api/v1/users/me/phone" not in paths
    assert promoted == []
