from datetime import datetime, timedelta, timezone
from pathlib import Path

from httpx import ASGITransport, AsyncClient
from sqlalchemy import text

from core.config import settings
from core.security import create_access_token, create_refresh_token, decode_access_token
from db.db import SessionLocal, engine
from db.db_models import User
from main import app

API = "/exchange/api/v1"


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


async def allow_employee(bx_id: int, *, manage: bool = False) -> None:
    async with SessionLocal() as db:
        if await db.get(User, bx_id) is not None:
            return
        db.add(
            User(
                id=bx_id,
                personal_photo="",
                perm_files_upload=False,
                perm_news_publish=False,
                perm_users_manage=manage,
                updated_at=datetime.now(timezone.utc),
            )
        )
        await db.commit()


async def sign_in(http: AsyncClient, oauth, *, bx_id: int, manage: bool = False):
    await allow_employee(bx_id, manage=manage)
    oauth.user_id = bx_id
    return await http.get("/oauth/callback", params={"code": "bitrix-code", "member_id": "m"})


async def test_health():
    async with await client() as http:
        response = await http.get("/exchange/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


async def test_user_id_is_bitrix_id():
    async with engine.connect() as conn:
        leftover = await conn.execute(
            text(
                "SELECT column_name FROM information_schema.columns "
                "WHERE table_name = 'users' "
                "AND column_name IN ('password_hash', 'email', 'registration_source', 'login', 'bitrix_user_id', 'is_admin')"
            )
        )
        assert leftover.first() is None
        updated = await conn.execute(
            text(
                "SELECT 1 FROM information_schema.columns "
                "WHERE table_name = 'users' AND column_name = 'updated_at'"
            )
        )
        assert updated.first() is not None
        oauth_table = await conn.execute(
            text("SELECT 1 FROM information_schema.tables WHERE table_name = 'bitrix_oauth'")
        )
    assert oauth_table.first() is None


async def test_migrations_drop_lk_column():
    async with engine.connect() as conn:
        found = await conn.execute(
            text(
                "SELECT 1 FROM information_schema.columns "
                "WHERE table_name = 'users' AND column_name = 'lk_user_id'"
            )
        )
    assert found.first() is None


async def test_bitrix_callback_issues_tokens_and_skips_fresh_profile(oauth):
    oauth.user_id = 10
    oauth.profile = {"NAME": "Ivan", "LAST_NAME": "Ivanov", "PERSONAL_PHOTO": "http://photo"}
    async with await client() as http:
        ok = await http.get("/oauth/callback", params={"code": "bitrix-code", "member_id": "m"})
        assert ok.status_code == 200, ok.text
        body = ok.json()
        assert body["token_type"] == "bearer"
        assert body["access_token"]
        assert body["refresh_token"]
        assert "secret-value" not in ok.text
        assert decode_access_token(body["access_token"]) == 10
        assert oauth.profile_calls == 1
        me = await http.get(f"{API}/users/me/permissions", headers=bearer(body["access_token"]))
        assert me.status_code == 200, me.text
        assert me.json()["id"] == 10
        assert me.json()["perm_users_manage"] is False

        again = await http.get("/oauth/callback", params={"code": "bitrix-code", "member_id": "m"})
        assert again.status_code == 200, again.text
        assert oauth.profile_calls == 2

        anon = await http.get(f"{API}/folders")
        assert anon.status_code == 401


async def test_bitrix_callback_refreshes_stale_profile(oauth):
    oauth.user_id = 10
    oauth.profile = {"NAME": "New", "LAST_NAME": "Name", "PERSONAL_PHOTO": "http://new"}
    async with SessionLocal() as db:
        db.add(
            User(
                id=10,
                personal_photo="http://old",
                name="Old",
                last_name="User",
                perm_files_upload=False,
                updated_at=datetime.now(timezone.utc) - timedelta(days=6),
            )
        )
        await db.commit()
    async with await client() as http:
        ok = await http.get("/oauth/callback", params={"code": "bitrix-code", "member_id": "m"})
        assert ok.status_code == 200, ok.text
    async with SessionLocal() as db:
        user = await db.get(User, 10)
        assert user.name == "New"
        assert user.personal_photo == "http://new"
        assert user.perm_files_upload is False


async def test_bitrix_callback_without_code_is_unauthorized():
    async with await client() as http:
        response = await http.get("/oauth/callback")
    assert response.status_code == 401
    assert response.json()["detail"] == "Unauthorized"


async def test_bitrix_callback_rejects_bad_code_profile_and_inactive(oauth):
    async with await client() as http:
        oauth.fail = "grant"
        denied = await http.get("/oauth/callback", params={"code": "bitrix-code"})
        assert denied.status_code == 401

        oauth.fail = "profile"
        oauth.user_id = 77
        down = await http.get("/oauth/callback", params={"code": "bitrix-code"})
        assert down.status_code == 503
        assert "secret" not in down.text

        oauth.fail = None
        oauth.profile = []
        oauth.user_id = 78
        inactive = await http.get("/oauth/callback", params={"code": "bitrix-code"})
        assert inactive.status_code == 403
    async with SessionLocal() as db:
        assert await db.get(User, 78) is None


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
