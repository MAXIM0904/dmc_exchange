from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import parse_qsl, urlsplit

import httpx
from httpx import ASGITransport, AsyncClient
from sqlalchemy import func, select, text, update

from core.config import settings
from core.security import decode_access_token
from db.db import SessionLocal, engine
from db.db_models import RefreshToken, User
from main import app
from services.bitrix import BitrixClient, BitrixError

API = "/exchange/api/v1"
PORTAL = "portal.example"
SECRET = "secret-value"


def bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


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


async def callback(http: AsyncClient, state: str, *, domain: str = PORTAL, code: str = "bitrix-code"):
    return await http.get(
        f"{API}/auth/bitrix/callback",
        params={"code": code, "state": state, "domain": domain, "member_id": "member-1"},
    )


async def sign_in(http: AsyncClient, oauth, *, bx_id: int, email: str, active: bool = True):
    oauth.profile = {"ID": str(bx_id), "EMAIL": email, "ACTIVE": active}
    state = await start_login(http)
    back = await callback(http, state)
    query = redirect_query(back)
    assert "code" in query, back.headers.get("location")
    assert SECRET not in back.headers["location"]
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
        nullable = await conn.execute(
            text(
                "SELECT is_nullable FROM information_schema.columns "
                "WHERE table_name = 'users' AND column_name = 'password_hash'"
            )
        )
        assert nullable.scalar_one() == "YES"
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
        ok = await sign_in(http, oauth, bx_id=10, email="ivan@example.com")
        assert ok.status_code == 200, ok.text
        body = ok.json()
        assert body["token_type"] == "bearer"
        assert body["access_token"]
        assert body["refresh_token"]
        assert "secret-value" not in ok.text
        assert decode_access_token(body["access_token"])

        again = await sign_in(http, oauth, bx_id=10, email="ivan@example.com")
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
        bad_code = await callback(http, state)
        assert redirect_query(bad_code)["error"] == "unauthorized"
        oauth.fail = None

        missing = await http.get(f"{API}/auth/bitrix/callback", params={"domain": PORTAL})
        assert redirect_query(missing)["error"] == "unauthorized"


async def test_inactive_bitrix_user_is_forbidden(oauth):
    async with await client() as http:
        oauth.profile = {"ID": "11", "EMAIL": "old@example.com", "ACTIVE": False}
        state = await start_login(http)
        back = await callback(http, state)
        assert redirect_query(back)["error"] == "forbidden"
        assert "code" not in redirect_query(back)
        async with SessionLocal() as db:
            count = await db.scalar(select(func.count()).select_from(User))
        assert count == 0

        logged = await sign_in(http, oauth, bx_id=15, email="ivan@example.com")
        assert logged.status_code == 200, logged.text
        oauth.profile["ACTIVE"] = False
        denied = await http.post(
            f"{API}/auth/refresh",
            json={"refresh_token": logged.json()["refresh_token"]},
        )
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
        logged = await sign_in(http, oauth, bx_id=16, email="ivan@example.com")
        assert logged.status_code == 200, logged.text
        oauth.fail = "rest"
        response = await http.post(
            f"{API}/auth/refresh",
            json={"refresh_token": logged.json()["refresh_token"]},
        )
    assert response.status_code == 503, response.text
    assert response.json()["detail"] == "Bitrix unavailable"
    assert "secret" not in response.text
    assert "webhook" not in response.text


async def test_refresh_renews_bitrix_token_only_when_expired(oauth):
    async with await client() as http:
        logged = await sign_in(http, oauth, bx_id=18, email="ivan@example.com")
        assert oauth.refresh_calls == 0
        rotated = await http.post(
            f"{API}/auth/refresh",
            json={"refresh_token": logged.json()["refresh_token"]},
        )
        assert rotated.status_code == 200, rotated.text
        assert oauth.refresh_calls == 0

        oauth.expired_once = True
        renewed = await http.post(
            f"{API}/auth/refresh",
            json={"refresh_token": rotated.json()["refresh_token"]},
        )
        assert renewed.status_code == 200, renewed.text
        assert oauth.refresh_calls == 1
        assert "access-2" in oauth.current_auths


async def test_refresh_rotation_reuse_logout_and_expiry(oauth):
    async with await client() as http:
        first = await sign_in(http, oauth, bx_id=16, email="ivan@example.com")
        other = await sign_in(http, oauth, bx_id=16, email="ivan@example.com")
        refresh_a = first.json()["refresh_token"]
        access_a = first.json()["access_token"]
        refresh_b = other.json()["refresh_token"]

        rotated = await http.post(f"{API}/auth/refresh", json={"refresh_token": refresh_a})
        assert rotated.status_code == 200, rotated.text
        refresh_new = rotated.json()["refresh_token"]
        assert refresh_new != refresh_a

        reused = await http.post(f"{API}/auth/refresh", json={"refresh_token": refresh_a})
        assert reused.status_code == 401
        killed = await http.post(f"{API}/auth/refresh", json={"refresh_token": refresh_new})
        assert killed.status_code == 401
        other_session = await http.post(f"{API}/auth/refresh", json={"refresh_token": refresh_b})
        assert other_session.status_code == 401

        again = await sign_in(http, oauth, bx_id=16, email="ivan@example.com")
        access = again.json()["access_token"]
        refresh = again.json()["refresh_token"]
        logged_out = await http.post(f"{API}/auth/logout", headers=bearer(access))
        assert logged_out.status_code == 204
        still_open = await http.get(f"{API}/folders", headers=bearer(access))
        assert still_open.status_code == 200
        after_logout = await http.post(f"{API}/auth/refresh", json={"refresh_token": refresh})
        assert after_logout.status_code == 401

        fresh = await sign_in(http, oauth, bx_id=16, email="ivan@example.com")
        async with SessionLocal() as db:
            await db.execute(
                update(RefreshToken).values(expires_at=datetime.now(timezone.utc) - timedelta(minutes=1))
            )
            await db.commit()
        expired = await http.post(
            f"{API}/auth/refresh",
            json={"refresh_token": fresh.json()["refresh_token"]},
        )
        assert expired.status_code == 401, expired.text
        assert access_a


async def _admin_and_user(http: AsyncClient, oauth):
    admin_login = await sign_in(http, oauth, bx_id=1, email="admin@example.com")
    assert admin_login.status_code == 200, admin_login.text
    admin_token = admin_login.json()["access_token"]
    admin_perms = await http.get(f"{API}/users/me/permissions", headers=bearer(admin_token))
    assert admin_perms.json()["perm_users_manage"] is True
    assert admin_perms.json()["perm_files_upload"] is False
    assert admin_perms.json()["perm_news_publish"] is False

    user_login = await sign_in(http, oauth, bx_id=2, email="ivan@example.com")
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
