"""The judge seeder against the real schema, the real API and the fake Supabase Auth."""

import asyncio
import os
import uuid
from dataclasses import replace
from pathlib import Path
from typing import Any

import asyncpg

from app.tools.judge_accounts import Config, load_config, seed_judge_accounts
from tests.support.fake_supabase import _hash_password

from .conftest import Harness

ENV = {
    "API_BASE_URL": "https://api.example.test",
    "SUPABASE_URL": "https://project.example.test",
    "SUPABASE_SERVICE_ROLE_KEY": "test-service-role-key",
    "DATABASE_URL": "postgresql://unused",
    "JUDGE_USER1_EMAIL": "judge-one@example.com",
    "JUDGE_USER1_PASSWORD": "Alpha-Judge-Pass-1",
    "JUDGE_USER2_EMAIL": "judge-two@example.com",
    "JUDGE_USER2_PASSWORD": "Bravo-Judge-Pass-2",
    "JUDGE_ADMIN_EMAIL": "judge-admin@example.com",
    "JUDGE_ADMIN_PASSWORD": "Charlie-Judge-Pass-3",
}


class FakeSupabaseAdmin:
    """The Supabase admin API, backed by the in-process fake."""

    def __init__(self, harness: Harness) -> None:
        self.harness = harness

    def ensure_user(self, email: str, password: str, display_name: str) -> str:
        fake = self.harness.fake
        existing = fake.users.get(email)
        if existing is None:
            return str(
                self.harness.client.portal.call(  # type: ignore[union-attr]
                    fake.create_confirmed_user, email, password, display_name
                )
            )
        existing.password_hash = _hash_password(password, os.urandom(16))
        existing.confirmed = True
        return existing.id


def run_seed(harness: Harness, config: Config) -> list[str]:
    log: list[str] = []

    def promote(user_id: str) -> None:
        harness.sql("update public.profiles set role = 'admin' where id = $1", uuid.UUID(user_id))

    seed_judge_accounts(
        config,
        api=harness.client,
        auth_admin=FakeSupabaseAdmin(harness),
        promote_admin=promote,
        say=log.append,
    )
    return log


def sign_in(harness: Harness, email: str, password: str) -> dict[str, str] | None:
    response = harness.login(email, password)
    if response.status_code != 200:
        return None
    return {"Authorization": f"Bearer {response.json()['data']['access_token']}"}


def test_seed_creates_working_judge_accounts(harness: Harness) -> None:
    config = load_config(ENV)
    log = run_seed(harness, config)

    one = sign_in(harness, config.user1.email, config.user1.password)
    two = sign_in(harness, config.user2.email, config.user2.password)
    admin = sign_in(harness, config.admin.email, config.admin.password)
    assert one and two and admin

    me_one = harness.client.get("/api/v1/users/me", headers=one).json()["data"]
    assert me_one["username"] == "judge_one"
    assert me_one["phone"]["verification_mode"] == "simulated"
    me_two = harness.client.get("/api/v1/users/me", headers=two).json()["data"]
    assert me_two["phone"]["verification_mode"] == "simulated"

    # The administrator role is real: the admin dashboard answers for admin, refuses the others.
    assert harness.client.get("/api/v1/admin/dashboard", headers=admin).status_code == 200
    assert harness.client.get("/api/v1/admin/dashboard", headers=one).status_code == 403
    assert harness.profile(harness.user_id(one))["role"] == "user"

    # The two users are contacts with a short fictional conversation.
    conversation = harness.client.post(
        "/api/v1/conversations", headers=one, json={"user_id": me_two["id"]}
    ).json()["data"]
    history = harness.client.get(
        f"/api/v1/conversations/{conversation['id']}/messages", headers=two
    ).json()["data"]["messages"]
    assert len(history) == 2

    assert not any(secret in line for line in log for secret in (config.user1.password, "Judge"))


def test_running_the_seed_again_changes_nothing_but_the_passwords(harness: Harness) -> None:
    base = load_config(
        {
            **ENV,
            "JUDGE_USER1_EMAIL": "again-one@example.com",
            "JUDGE_USER2_EMAIL": "again-two@example.com",
            "JUDGE_ADMIN_EMAIL": "again-admin@example.com",
        }
    )
    # The database is shared with the other test, and usernames are unique.
    config = replace(
        base,
        user1=replace(base.user1, username="again_one", mobile="+639170000201"),
        user2=replace(base.user2, username="again_two", mobile="+639170000202"),
        admin=replace(base.admin, username="again_admin"),
    )
    run_seed(harness, config)
    rotated = replace(config, user1=replace(config.user1, password="Delta-Rotated-Pass-4"))
    run_seed(harness, rotated)

    assert sign_in(harness, config.user1.email, "Alpha-Judge-Pass-1") is None
    one = sign_in(harness, config.user1.email, "Delta-Rotated-Pass-4")
    assert one is not None
    two = sign_in(harness, config.user2.email, config.user2.password)
    assert two is not None

    two_id = harness.user_id(two)
    conversation = harness.client.post(
        "/api/v1/conversations", headers=one, json={"user_id": two_id}
    ).json()["data"]
    history = harness.client.get(
        f"/api/v1/conversations/{conversation['id']}/messages", headers=one
    ).json()["data"]["messages"]
    assert len(history) == 2  # not duplicated by the second run


# -- supabase/seed/hosted/judge_demo_data.sql ---------------------------------------------------

HOSTED_SEED = (
    Path(__file__).resolve().parents[3] / "supabase" / "seed" / "hosted" / "judge_demo_data.sql"
)


def ensure_default_judges(harness: Harness) -> None:
    """The hosted seed looks the judges up by username. Tests share one database."""
    if harness.sql("select 1 from public.profiles where username = 'judge_one'"):
        return
    config = load_config(
        {
            **ENV,
            "JUDGE_USER1_EMAIL": "hosted-one@example.com",
            "JUDGE_USER2_EMAIL": "hosted-two@example.com",
            "JUDGE_ADMIN_EMAIL": "hosted-admin@example.com",
        }
    )
    run_seed(harness, config)


async def _apply_hosted_seed(database_url: str) -> dict[str, Any]:
    """Runs the file in one transaction, inspects the result, and rolls everything back."""
    script = HOSTED_SEED.read_text(encoding="utf-8")
    connection = await asyncpg.connect(database_url, statement_cache_size=0)
    results: dict[str, Any] = {}
    try:
        transaction = connection.transaction()
        await transaction.start()
        try:
            await connection.execute(script)

            async def count(sql: str) -> int:
                return int(await connection.fetchval(sql))

            results["people"] = await count(
                "select count(*) from auth.users where email like '%@demo.chikka.test'"
            )
            results["with_password"] = await count(
                "select count(*) from auth.users where email like '%@demo.chikka.test' "
                "and encrypted_password is not null"
            )
            results["dev_accounts"] = await count(
                "select count(*) from auth.users where email like '%@chikka.test'"
            )
            results["admins"] = await count(
                "select count(*) from public.profiles where role = 'admin' "
                "and username like 'demo\\_%'"
            )
            results["judge_roles"] = {
                row["username"]: row["role"]
                for row in await connection.fetch(
                    "select username, role from public.profiles "
                    "where username in ('judge_one', 'judge_two', 'judge_admin')"
                )
            }
            results["judge_one_contacts"] = await count(
                "select count(*) from public.contacts where owner_id = "
                "(select id from public.profiles where username = 'judge_one')"
            )
            results["judge_one_sms"] = await count(
                "select count(*) from public.messages where channel = 'sms' and is_simulated "
                "and sender_user_id = (select id from public.profiles where username = 'judge_one')"
            )
            results["live_sms"] = await count(
                "select count(*) from public.messages where channel = 'sms' and not is_simulated"
            )
            results["judge_ai_logs"] = await count(
                "select count(*) from public.ai_assistance_logs where user_id in "
                "(select id from public.profiles where username in ('judge_one', 'judge_two'))"
            )
            results["delivery_states"] = {
                row["status"]
                for row in await connection.fetch(
                    "select distinct status from public.message_deliveries where channel = 'sms'"
                )
            }
            # Running it twice must stop, and the failure must not undo the first run.
            try:
                async with connection.transaction():
                    await connection.execute(script)
                results["second_run"] = "ran again"
            except asyncpg.PostgresError as error:
                results["second_run"] = str(error)
        finally:
            await transaction.rollback()
        results["after_rollback"] = await connection.fetchval(
            "select count(*) from auth.users where email like '%@demo.chikka.test'"
        )
    finally:
        await connection.close()
    return results


def test_hosted_demo_seed_adds_data_without_any_way_to_sign_in(harness: Harness) -> None:
    ensure_default_judges(harness)
    result = asyncio.run(_apply_hosted_seed(harness.database_url))

    assert result["people"] == 17
    assert result["with_password"] == 0  # nobody new can sign in
    assert result["dev_accounts"] == 0  # no public-password account was created
    assert result["admins"] == 0  # the only administrator is the judge account
    assert result["judge_roles"] == {
        "judge_one": "user",
        "judge_two": "user",
        "judge_admin": "admin",
    }
    assert result["judge_one_contacts"] >= 3  # judge_two, a fictional person, SMS contacts
    assert result["judge_one_sms"] > 0
    assert result["live_sms"] == 0  # everything is simulated
    assert result["judge_ai_logs"] == 0  # the assistant starts off for the judges
    assert {"delivered", "failed", "queued"} <= result["delivery_states"]
    assert "already present" in result["second_run"]
    assert result["after_rollback"] == 0  # this test leaves the shared database as it found it


def test_hosted_demo_seed_refuses_without_the_judge_accounts_and_publishes_no_password(
    harness: Harness,
) -> None:
    text = HOSTED_SEED.read_text(encoding="utf-8")
    assert "dev-password-only" not in text
    assert "crypt(" not in text
    assert "app.environment" not in text  # not guarded by a setting that is normally unset
    assert "judge_admin" in text and "Judge accounts missing" in text
