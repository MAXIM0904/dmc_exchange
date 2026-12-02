from pathlib import Path
from urllib.parse import parse_qsl, urlsplit

import httpx
from httpx import ASGITransport, AsyncClient
from sqlalchemy import func, select, text

from core.config import settings
from core.security import create_access_token, create_refresh_token, decode_access_token
from db.db import SessionLocal, engine
from db.db_models import User
from main import app
from services.bitrix import BitrixClient, BitrixError

API = "/exchange/api/v1"
PORTAL = "portal.example"
SECRET = "secret-value"


def bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


async def renew(http: AsyncClient, access: str, refresh: str):
    return await http.post(
        f"{API}/auth/refresh",
        json={"refresh_token": refresh},
        headers=bearer(access),
    )


async def client():
    transport = ASGITransport(app=app)
    return AsyncClient(transport=transport, base_url="http://test")


def redirect_query(response: httpx.Response) -> dict[str, str]:
    assert response.status_code == 302, response.text
    return dict(parse_qsl(urlsplit(response.headers["location"]).query))


async def start_login(http: AsyncClient) -> str:
    response = await http.get(f"{API}/auth/bitrix")
    query = redirect_query(response)
    location = response.headers["location"]
    assert "client_secret" not in location
    assert SECRET not in location
    assert PORTAL in location
    assert "client_id=app.test" in location
    return query["state"]


async def callback(
    http: AsyncClient,
    state: str,
    *,
    domain: str | None = PORTAL,
    code: str = "bitrix-code",
):
    params: dict[str, str] = {"code": code, "state": state}
    if domain is not None:
        params["domain"] = domain
        params["member_id"] = "member-1"
    return await http.get("/oauth/callback", params=params)


async def allow_employee(bx_id: int, *, manage: bool = False) -> None:
    async with SessionLocal() as db:
        found = await db.scalar(select(User).where(User.bitrix_user_id == bx_id))
        if found is not None:
            return
        db.add(
            User(
                login=f"bx{bx_id}",
                bitrix_user_id=bx_id,
                perm_users_manage=manage,
            )
        )
        await db.commit()


async def sign_in(http: AsyncClient, oauth, *, bx_id: int, active: bool = True, manage: bool = False):
    await allow_employee(bx_id, manage=manage)
    oauth.profile = {"ID": str(bx_id), "NAME": "Ivan", "LAST_NAME": "Ivanov"}
    oauth.inactive = not active
    state = await start_login(http)
    back = await callback(http, state, domain=None)
    query = redirect_query(back)
    assert "code" in query, back.headers.get("location")
    location = back.headers["location"]
    assert SECRET not in location
    assert "access-1" not in location
    assert "refresh-b24" not in location
    return await http.post(f"{API}/auth/bitrix/complete", json={"code": query["code"]})


async def test_start_without_portal_is_unavailable():
    previous = settings.bitrix_portal
    settings.bitrix_portal = " "
    try:
        async with await client() as http:
            response = await http.get(f"{API}/auth/bitrix")
    finally:
        settings.bitrix_portal = previous
    assert response.status_code == 503
    assert response.json()["detail"] == "Bitrix unavailable"
    assert SECRET not in response.text


async def test_health():
    async with await client() as http:
        response = await http.get("/exchange/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


async def test_oauth_schema():
    async with engine.connect() as conn:
        leftover = await conn.execute(
            text(
                "SELECT column_name FROM information_schema.columns "
                "WHERE table_name = 'users' "
                "AND column_name IN ('password_hash', 'email', 'registration_source')"
            )
        )
        assert leftover.first() is None
        found = await conn.execute(
            text("SELECT 1 FROM information_schema.tables WHERE table_name = 'bitrix_oauth'")
        )
    assert found.first() is not None


async def test_migrations_drop_lk_column():
    async with engine.connect() as conn:
        found = await conn.execute(
            text(
                "SELECT 1 FROM information_schema.columns "
                "WHERE table_name = 'users' AND column_name = 'lk_user_id'"
            )
        )
    assert found.first() is None


async def test_oauth_login_issues_service_tokens(oauth):
    async with await client() as http:
        ok = await sign_in(http, oauth, bx_id=10)
        assert ok.status_code == 200, ok.text
        body = ok.json()
        assert body["token_type"] == "bearer"
        assert body["access_token"]
        assert body["refresh_token"]
        assert "secret-value" not in ok.text
        assert "access-1" not in ok.text
        assert decode_access_token(body["access_token"])
        me = await http.get(f"{API}/users/me/permissions", headers=bearer(body["access_token"]))
        assert me.status_code == 200, me.text
        assert me.json()["login"] == "bx10"
        assert me.json()["perm_users_manage"] is False

        again = await sign_in(http, oauth, bx_id=10)
        assert again.status_code == 200, again.text
        assert decode_access_token(again.json()["access_token"]) == decode_access_token(body["access_token"])

        anon = await http.get(f"{API}/folders")
        assert anon.status_code == 401

        reused = await http.post(f"{API}/auth/bitrix/complete", json={"code": "missing"})
        assert reused.status_code == 401
        assert reused.json()["detail"] == "Unauthorized"


async def test_oauth_callback_rejects_bad_state_domain_and_code(oauth):
    async with await client() as http:
        state = await start_login(http)
        wrong_domain = await callback(http, state, domain="evil.example")
        assert redirect_query(wrong_domain)["error"] == "unauthorized"

        state = await start_login(http)
        oauth.fail = "grant"
        bad_code = await callback(http, state, domain=None)
        assert redirect_query(bad_code)["error"] == "unauthorized"
        oauth.fail = None

        state = await start_login(http)
        oauth.foreign = True
        foreign = await callback(http, state, domain=None)
        assert redirect_query(foreign)["error"] == "unauthorized"
        oauth.foreign = False

        missing = await http.get("/oauth/callback", params={"domain": PORTAL})
        assert redirect_query(missing)["error"] == "unauthorized"


async def test_inactive_bitrix_user_is_forbidden(oauth):
    async with await client() as http:
        oauth.profile = {"ID": "11", "NAME": "Old", "LAST_NAME": "User"}
        oauth.inactive = True
        state = await start_login(http)
        back = await callback(http, state, domain=None)
        assert redirect_query(back)["error"] == "forbidden"
        assert "code" not in redirect_query(back)
        oauth.inactive = False
        oauth.fail = "access"
        state = await start_login(http)
        denied_app = await callback(http, state, domain=None)
        assert redirect_query(denied_app)["error"] == "forbidden"
        oauth.fail = None
        oauth.profile = {"ID": "77", "NAME": "No", "LAST_NAME": "Access"}
        state = await start_login(http)
        unknown = await callback(http, state, domain=None)
        assert redirect_query(unknown)["error"] == "forbidden"
        async with SessionLocal() as db:
            count = await db.scalar(select(func.count()).select_from(User))
        assert count == 0

        logged = await sign_in(http, oauth, bx_id=15)
        assert logged.status_code == 200, logged.text
        oauth.inactive = True
        denied = await renew(http, logged.json()["access_token"], logged.json()["refresh_token"])
        assert denied.status_code == 403
        assert denied.json()["detail"] == "Forbidden"


async def test_bitrix_call_drops_webhook_from_the_error(monkeypatch):
    replies = iter(
        (
            httpx.Response(500),
            httpx.Response(200, json={"error": "bad", "error_description": "https://secret.example/rest/1/token"}),
        )
    )

    def handler(_request: httpx.Request) -> httpx.Response:
        return next(replies)

    monkeypatch.setattr(
        "services.bitrix.http_client",
        lambda: httpx.AsyncClient(transport=httpx.MockTransport(handler)),
    )
    bitrix = BitrixClient("https://secret.example/rest/1/token")
    for _ in range(2):
        try:
            await bitrix.call("user.get", {"ID": 1})
            assert False, "expected BitrixError"
        except BitrixError as exc:
            assert str(exc) == "bitrix request failed"
            assert "secret" not in str(exc)


async def test_bitrix_outage_hides_the_reason(oauth):
    async with await client() as http:
        oauth.fail = "token"
        state = await start_login(http)
        back = await callback(http, state)
        assert redirect_query(back)["error"] == "unavailable"
        assert "secret-value" not in back.headers["location"]
        assert "secret.example" not in back.headers["location"]
        assert "webhook" not in back.headers["location"]

        oauth.fail = None
        logged = await sign_in(http, oauth, bx_id=16)
        assert logged.status_code == 200, logged.text
        oauth.fail = "rest"
        response = await renew(http, logged.json()["access_token"], logged.json()["refresh_token"])
    assert response.status_code == 503, response.text
    assert response.json()["detail"] == "Bitrix unavailable"
    assert "secret" not in response.text
    assert "webhook" not in response.text


async def test_refresh_renews_bitrix_token_only_when_expired(oauth):
    async with await client() as http:
        logged = await sign_in(http, oauth, bx_id=18)
        assert oauth.refresh_calls == 0
        rotated = await renew(http, logged.json()["access_token"], logged.json()["refresh_token"])
        assert rotated.status_code == 200, rotated.text
        assert oauth.refresh_calls == 0

        oauth.expired_once = True
        renewed = await renew(http, rotated.json()["access_token"], rotated.json()["refresh_token"])
        assert renewed.status_code == 200, renewed.text
        assert oauth.refresh_calls == 1
        assert "access-2" in oauth.current_auths


async def test_refresh_rotation_reuse_logout_and_expiry(oauth):
    async with await client() as http:
        first = await sign_in(http, oauth, bx_id=16)
        other = await sign_in(http, oauth, bx_id=17)
        access_a = first.json()["access_token"]
        refresh_a = first.json()["refresh_token"]
        access_b = other.json()["access_token"]
        refresh_b = other.json()["refresh_token"]

        rotated = await renew(http, access_a, refresh_a)
        assert rotated.status_code == 200, rotated.text
        assert rotated.json()["refresh_token"] != refresh_a
        reused = await renew(http, access_a, refresh_a)
        assert reused.status_code == 200, reused.text

        mismatch = await renew(http, access_b, refresh_a)
        assert mismatch.status_code == 401
        assert mismatch.json()["detail"] == "Unauthorized"
        own = await renew(http, access_b, refresh_b)
        assert own.status_code == 200, own.text

        user_id = decode_access_token(access_a)
        previous_minutes = settings.access_token_expire_minutes
        settings.access_token_expire_minutes = -1
        try:
            expired_access, _ = create_access_token(user_id)
        finally:
            settings.access_token_expire_minutes = previous_minutes
        stale = await http.get(f"{API}/folders", headers=bearer(expired_access))
        assert stale.status_code == 401
        renewed = await renew(http, expired_access, refresh_a)
        assert renewed.status_code == 200, renewed.text

        logged_out = await http.post(f"{API}/auth/logout", headers=bearer(access_a))
        assert logged_out.status_code == 204
        still_open = await http.get(f"{API}/folders", headers=bearer(access_a))
        assert still_open.status_code == 200
        after_logout = await renew(http, access_a, refresh_a)
        assert after_logout.status_code == 200, after_logout.text

        previous_days = settings.refresh_token_expire_days
        settings.refresh_token_expire_days = -1
        try:
            expired_refresh = create_refresh_token(user_id)
        finally:
            settings.refresh_token_expire_days = previous_days
        expired = await renew(http, access_a, expired_refresh)
        assert expired.status_code == 401, expired.text
        missing = await http.post(f"{API}/auth/refresh", json={"refresh_token": refresh_b})
        assert missing.status_code == 401


async def _admin_and_user(http: AsyncClient, oauth):
    admin_login = await sign_in(http, oauth, bx_id=1, manage=True)
    assert admin_login.status_code == 200, admin_login.text
    admin_token = admin_login.json()["access_token"]
    admin_perms = await http.get(f"{API}/users/me/permissions", headers=bearer(admin_token))
    assert admin_perms.json()["perm_users_manage"] is True
    assert admin_perms.json()["perm_files_upload"] is False
    assert admin_perms.json()["perm_news_publish"] is False

    user_login = await sign_in(http, oauth, bx_id=2)
    assert user_login.status_code == 200, user_login.text
    user_token = user_login.json()["access_token"]
    user_id = decode_access_token(user_token)
    return admin_token, user_token, user_id


async def test_permissions_files_folders_and_news(oauth):
    async with await client() as http:
        admin_token, user_token, user_id = await _admin_and_user(http, oauth)

        perms = await http.get(f"{API}/users/me/permissions", headers=bearer(user_token))
        assert perms.status_code == 200, perms.text
        assert perms.json()["perm_files_upload"] is False
        assert perms.json()["perm_news_publish"] is False

        denied_folder = await http.post(f"{API}/folders", json={"name": "docs"}, headers=bearer(user_token))
        assert denied_folder.status_code == 403
        denied_activity = await http.get(f"{API}/activity", headers=bearer(user_token))
        assert denied_activity.status_code == 403

        granted = await http.patch(
            f"{API}/users/{user_id}/permissions",
            json={"perm_files_upload": True, "perm_news_publish": True},
            headers=bearer(admin_token),
        )
        assert granted.status_code == 200, granted.text
        assert granted.json()["perm_users_manage"] is False
        assert granted.json()["perm_files_upload"] is True

        root = await http.post(f"{API}/folders", json={"name": "docs"}, headers=bearer(user_token))
        assert root.status_code == 201, root.text
        root_id = root.json()["id"]
        child = await http.post(
            f"{API}/folders",
            json={"name": "docs", "parent_id": root_id},
            headers=bearer(user_token),
        )
        assert child.status_code == 201, child.text
        duplicate = await http.post(f"{API}/folders", json={"name": "docs"}, headers=bearer(user_token))
        assert duplicate.status_code == 409

        missing_parent = await http.patch(
            f"{API}/folders/{root_id}",
            json={"parent_id": 99999},
            headers=bearer(user_token),
        )
        assert missing_parent.status_code == 404, missing_parent.text

        cycle = await http.patch(
            f"{API}/folders/{root_id}",
            json={"parent_id": child.json()["id"]},
            headers=bearer(user_token),
        )
        assert cycle.status_code == 409

        uploaded = await http.post(
            f"{API}/files",
            headers=bearer(user_token),
            files={"upload": ("../../notes.txt", b"hello", "text/plain")},
            data={"folder_id": str(root_id)},
        )
        assert uploaded.status_code == 201, uploaded.text
        assert uploaded.json()["display_name"] == "notes.txt"
        file_id = uploaded.json()["id"]

        blank = await http.post(
            f"{API}/files",
            headers=bearer(user_token),
            files={"upload": ("////", b"x", "text/plain")},
        )
        assert blank.status_code == 422, blank.text

        renamed = await http.patch(
            f"{API}/files/{file_id}",
            json={"display_name": "a/b/"},
            headers=bearer(user_token),
        )
        assert renamed.status_code == 422, renamed.text

        moved = await http.patch(
            f"{API}/files/{file_id}",
            json={"folder_id": None},
            headers=bearer(user_token),
        )
        assert moved.status_code == 200, moved.text
        assert moved.json()["folder_id"] is None

        listed = await http.get(f"{API}/files", headers=bearer(admin_token))
        assert listed.status_code == 200
        assert listed.json()[0]["display_name"] == "notes.txt"

        downloaded = await http.get(f"{API}/files/{file_id}/content", headers=bearer(admin_token))
        assert downloaded.status_code == 200
        assert downloaded.content == b"hello"

        blocked = await http.delete(f"{API}/folders/{root_id}", headers=bearer(user_token))
        assert blocked.status_code == 409

        removed = await http.delete(f"{API}/files/{file_id}", headers=bearer(user_token))
        assert removed.status_code == 204
        removed_child = await http.delete(f"{API}/folders/{child.json()['id']}", headers=bearer(user_token))
        assert removed_child.status_code == 204
        removed_root = await http.delete(f"{API}/folders/{root_id}", headers=bearer(user_token))
        assert removed_root.status_code == 204

        hidden = await http.post(
            f"{API}/news",
            json={"title": "Черновик", "body": "текст", "is_published": False},
            headers=bearer(user_token),
        )
        assert hidden.status_code == 201, hidden.text
        news_id = hidden.json()["id"]
        hidden_list = await http.get(f"{API}/news", headers=bearer(admin_token))
        assert hidden_list.json() == []
        hidden_one = await http.get(f"{API}/news/{news_id}", headers=bearer(admin_token))
        assert hidden_one.status_code == 404

        published = await http.patch(
            f"{API}/news/{news_id}",
            json={"is_published": True},
            headers=bearer(user_token),
        )
        assert published.status_code == 200
        visible = await http.get(f"{API}/news", headers=bearer(admin_token))
        assert [row["title"] for row in visible.json()] == ["Черновик"]

        previous = settings.max_file_size_bytes
        settings.max_file_size_bytes = 4
        try:
            too_big = await http.post(
                f"{API}/files",
                headers=bearer(user_token),
                files={"upload": ("big.bin", b"12345", "application/octet-stream")},
            )
        finally:
            settings.max_file_size_bytes = previous
        assert too_big.status_code == 413, too_big.text
        assert not any(path.is_file() for path in Path(settings.files_dir).rglob("*"))

        journal = await http.get(
            f"{API}/activity",
            params={"action": "auth.login", "from": "2000-01-01T00:00:00Z"},
            headers=bearer(admin_token),
        )
        assert journal.status_code == 200, journal.text
        assert journal.json()
        assert {row["action"] for row in journal.json()} == {"auth.login"}

        future = await http.get(
            f"{API}/activity",
            params={"from": "2099-01-01T00:00:00Z"},
            headers=bearer(admin_token),
        )
        assert future.json() == []

        injected = await http.get(
            f"{API}/activity",
            params={"action": "auth.login' OR 1=1 --"},
            headers=bearer(admin_token),
        )
        assert injected.status_code == 200
        assert injected.json() == []
