import json
from datetime import datetime, timedelta, tzinfo
from typing import Any

import aiosqlite

from texts import (
    DEFAULT_CLOSED_TEMPLATE,
    DEFAULT_PLATFORMS,
    DEFAULT_POST_TEMPLATE,
    from_iso,
    to_iso,
    utc_now,
)


async def init_db(
    db_path: str,
    default_channel_id: str | None = None,
    default_post_interval: int = 20,
    default_auto_close: int = 90,
) -> None:
    async with aiosqlite.connect(db_path) as db:
        await db.execute("PRAGMA journal_mode=WAL;")
        await db.execute("PRAGMA foreign_keys=ON;")

        await db.execute(
            """
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER UNIQUE,
                username TEXT,
                full_name TEXT,
                role TEXT NOT NULL DEFAULT 'admin',
                is_active INTEGER NOT NULL DEFAULT 1,
                added_by INTEGER,
                added_at TEXT NOT NULL,
                created_at TEXT NOT NULL,
                expires_at TEXT,
                revoked_at TEXT,
                revoke_reason TEXT
            );
            """
        )
        await db.execute("CREATE INDEX IF NOT EXISTS idx_users_username ON users (LOWER(username));")
        await db.execute("CREATE INDEX IF NOT EXISTS idx_users_active_exp ON users (role, is_active, expires_at);")

        await db.execute(
            """
            CREATE TABLE IF NOT EXISTS platforms (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL UNIQUE,
                is_active INTEGER NOT NULL DEFAULT 1
            );
            """
        )

        await db.execute(
            """
            CREATE TABLE IF NOT EXISTS tasks (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                author_id INTEGER NOT NULL,
                author_username TEXT,
                author_name TEXT,
                platform TEXT NOT NULL,
                payment TEXT NOT NULL,
                quantity TEXT NOT NULL,
                description TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'draft',
                channel_id TEXT,
                channel_message_id INTEGER,
                post_url TEXT,
                created_at TEXT NOT NULL,
                scheduled_at TEXT,
                published_at TEXT,
                close_at TEXT,
                closed_at TEXT,
                close_reason TEXT
            );
            """
        )
        await db.execute("CREATE INDEX IF NOT EXISTS idx_tasks_status_sched ON tasks (status, scheduled_at);")
        await db.execute("CREATE INDEX IF NOT EXISTS idx_tasks_status_close ON tasks (status, close_at);")
        await db.execute("CREATE INDEX IF NOT EXISTS idx_tasks_published_at ON tasks (published_at);")
        await db.execute("CREATE INDEX IF NOT EXISTS idx_tasks_author ON tasks (author_id, created_at);")

        await db.execute(
            """
            CREATE TABLE IF NOT EXISTS settings (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            );
            """
        )

        await db.execute(
            """
            CREATE TABLE IF NOT EXISTS logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER,
                action TEXT NOT NULL,
                payload TEXT,
                created_at TEXT NOT NULL
            );
            """
        )
        await db.execute("CREATE INDEX IF NOT EXISTS idx_logs_created ON logs (created_at);")
        await db.execute("CREATE INDEX IF NOT EXISTS idx_logs_action ON logs (action, created_at);")

        await db.execute(
            """
            CREATE TABLE IF NOT EXISTS cant_write_requests (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                task_id INTEGER NOT NULL,
                executor_id INTEGER NOT NULL,
                executor_username TEXT,
                created_at TEXT NOT NULL
            );
            """
        )
        await db.execute(
            "CREATE INDEX IF NOT EXISTS idx_cw_task_exec ON cant_write_requests (task_id, executor_id, created_at);"
        )

        # Заполняем стартовые платформы, только если таблица пуста
        async with db.execute("SELECT COUNT(*) FROM platforms;") as cur:
            row = await cur.fetchone()
            if row and row[0] == 0:
                await db.executemany(
                    "INSERT OR IGNORE INTO platforms (name, is_active) VALUES (?, 1);",
                    [(name,) for name in DEFAULT_PLATFORMS],
                )

        # Стартовые настройки
        defaults = {
            "post_template": DEFAULT_POST_TEMPLATE,
            "closed_template": DEFAULT_CLOSED_TEMPLATE,
            "post_footer": "",
            "post_interval_minutes": str(default_post_interval),
            "auto_close_minutes": str(default_auto_close),
        }
        if default_channel_id:
            defaults["channel_id"] = default_channel_id

        for key, value in defaults.items():
            await db.execute(
                "INSERT OR IGNORE INTO settings (key, value) VALUES (?, ?);",
                (key, value),
            )

        await db.commit()


# ---------------------------------------------------------------------------
# Settings
# ---------------------------------------------------------------------------

async def get_setting(db_path: str, key: str, default: str = "") -> str:
    async with aiosqlite.connect(db_path) as db:
        async with db.execute("SELECT value FROM settings WHERE key = ?;", (key,)) as cur:
            row = await cur.fetchone()
            return row[0] if row else default


async def set_setting(db_path: str, key: str, value: str) -> None:
    async with aiosqlite.connect(db_path) as db:
        await db.execute(
            """
            INSERT INTO settings (key, value) VALUES (?, ?)
            ON CONFLICT(key) DO UPDATE SET value = excluded.value;
            """,
            (key, value),
        )
        await db.commit()


async def get_post_interval_minutes(db_path: str, default: int = 20) -> int:
    raw = await get_setting(db_path, "post_interval_minutes", "")
    try:
        val = int(raw)
        return val if val >= 0 else default
    except (TypeError, ValueError):
        return default


async def get_auto_close_minutes(db_path: str, default: int = 90) -> int:
    raw = await get_setting(db_path, "auto_close_minutes", "")
    try:
        val = int(raw)
        return val if val >= 1 else default
    except (TypeError, ValueError):
        return default


# ---------------------------------------------------------------------------
# Logs
# ---------------------------------------------------------------------------

async def add_log(
    db_path: str,
    user_id: int | None,
    action: str,
    payload: dict[str, Any] | None = None,
) -> None:
    now_iso = to_iso(utc_now())
    payload_str = json.dumps(payload, ensure_ascii=False) if payload is not None else None
    async with aiosqlite.connect(db_path) as db:
        await db.execute(
            "INSERT INTO logs (user_id, action, payload, created_at) VALUES (?, ?, ?, ?);",
            (user_id, action, payload_str, now_iso),
        )
        await db.commit()


async def get_recent_logs(
    db_path: str,
    limit: int = 20,
    actions: tuple[str, ...] | None = None,
) -> list[dict[str, Any]]:
    async with aiosqlite.connect(db_path) as db:
        db.row_factory = aiosqlite.Row
        if actions:
            placeholders = ",".join("?" for _ in actions)
            query = f"SELECT * FROM logs WHERE action IN ({placeholders}) ORDER BY id DESC LIMIT ?;"
            params = (*actions, limit)
        else:
            query = "SELECT * FROM logs ORDER BY id DESC LIMIT ?;"
            params = (limit,)
        async with db.execute(query, params) as cur:
            rows = await cur.fetchall()
            result = []
            for r in rows:
                d = dict(r)
                if d.get("payload"):
                    try:
                        d["payload_obj"] = json.loads(d["payload"])
                    except Exception:
                        d["payload_obj"] = {}
                else:
                    d["payload_obj"] = {}
                result.append(d)
            return result


# ---------------------------------------------------------------------------
# Users / Admins
# ---------------------------------------------------------------------------

async def get_admin_by_record_id(db_path: str, record_id: int) -> dict[str, Any] | None:
    async with aiosqlite.connect(db_path) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute("SELECT * FROM users WHERE id = ? AND role = 'admin';", (record_id,)) as cur:
            row = await cur.fetchone()
            return dict(row) if row else None


async def find_admin_record(
    db_path: str,
    user_id: int | None = None,
    username: str | None = None,
) -> dict[str, Any] | None:
    clean_un = username.lstrip("@").strip() if username else None
    async with aiosqlite.connect(db_path) as db:
        db.row_factory = aiosqlite.Row
        if user_id is not None:
            async with db.execute("SELECT * FROM users WHERE user_id = ?;", (user_id,)) as cur:
                row = await cur.fetchone()
                if row:
                    return dict(row)
        if clean_un:
            async with db.execute(
                "SELECT * FROM users WHERE LOWER(username) = LOWER(?);",
                (clean_un,),
            ) as cur:
                row = await cur.fetchone()
                if row:
                    return dict(row)
        return None


async def sync_admin_identity(
    db_path: str,
    user_id: int,
    username: str | None,
    full_name: str | None,
) -> dict[str, Any] | None:
    """Находит запись админа по user_id или @username и синхронизирует профиль."""
    clean_un = username.lstrip("@").strip() if username else None
    async with aiosqlite.connect(db_path) as db:
        db.row_factory = aiosqlite.Row
        row = None
        async with db.execute("SELECT * FROM users WHERE user_id = ?;", (user_id,)) as cur:
            row = await cur.fetchone()

        if row is None and clean_un:
            async with db.execute(
                "SELECT * FROM users WHERE user_id IS NULL AND LOWER(username) = LOWER(?);",
                (clean_un,),
            ) as cur:
                row = await cur.fetchone()

        if row is None:
            return None

        record = dict(row)
        needs_update = (
            record["user_id"] != user_id
            or (clean_un and record["username"] != clean_un)
            or (full_name and record["full_name"] != full_name)
        )
        if needs_update:
            await db.execute(
                "UPDATE users SET user_id = ?, username = COALESCE(?, username), full_name = COALESCE(?, full_name) WHERE id = ?;",
                (user_id, clean_un, full_name, record["id"]),
            )
            await db.commit()
            record["user_id"] = user_id
            if clean_un:
                record["username"] = clean_un
            if full_name:
                record["full_name"] = full_name
        return record


async def add_admin(
    db_path: str,
    *,
    user_id: int | None,
    username: str | None,
    full_name: str | None,
    added_by: int,
    days: int = 7,
) -> tuple[bool, dict[str, Any]]:
    """
    Добавляет нового админа (или реактивирует истёкшего/снятого).
    Возвращает (created_or_reactivated, record).
    Если админ уже активен и срок не истёк -> (False, existing_record).
    """
    now = utc_now()
    now_iso = to_iso(now)
    expires_iso = to_iso(now + timedelta(days=days))
    clean_un = username.lstrip("@").strip() if username else None

    existing = await find_admin_record(db_path, user_id=user_id, username=clean_un)
    if existing:
        exp_dt = from_iso(existing.get("expires_at"))
        if existing["is_active"] == 1 and exp_dt and exp_dt > now:
            return False, existing

        async with aiosqlite.connect(db_path) as db:
            await db.execute(
                """
                UPDATE users
                SET user_id = COALESCE(?, user_id),
                    username = COALESCE(?, username),
                    full_name = COALESCE(?, full_name),
                    role = 'admin',
                    is_active = 1,
                    added_by = ?,
                    added_at = ?,
                    expires_at = ?,
                    revoked_at = NULL,
                    revoke_reason = NULL
                WHERE id = ?;
                """,
                (user_id, clean_un, full_name, added_by, now_iso, expires_iso, existing["id"]),
            )
            await db.commit()
        updated = await get_admin_by_record_id(db_path, existing["id"])
        assert updated is not None
        await add_log(
            db_path,
            added_by,
            "admin_added",
            {
                "target_user_id": updated["user_id"],
                "target_username": updated["username"],
                "days": days,
                "expires_at": expires_iso,
                "reactivated": True,
            },
        )
        return True, updated

    async with aiosqlite.connect(db_path) as db:
        cur = await db.execute(
            """
            INSERT INTO users (
                user_id, username, full_name, role, is_active,
                added_by, added_at, created_at, expires_at, revoked_at, revoke_reason
            )
            VALUES (?, ?, ?, 'admin', 1, ?, ?, ?, ?, NULL, NULL);
            """,
            (user_id, clean_un, full_name, added_by, now_iso, now_iso, expires_iso),
        )
        new_id = cur.lastrowid
        await db.commit()

    created = await get_admin_by_record_id(db_path, int(new_id))
    assert created is not None
    await add_log(
        db_path,
        added_by,
        "admin_added",
        {
            "target_user_id": created["user_id"],
            "target_username": created["username"],
            "days": days,
            "expires_at": expires_iso,
        },
    )
    return True, created


async def extend_admin(
    db_path: str,
    record_id: int,
    days: int,
    owner_id: int,
) -> dict[str, Any] | None:
    record = await get_admin_by_record_id(db_path, record_id)
    if not record:
        return None

    now = utc_now()
    exp_dt = from_iso(record.get("expires_at"))
    # Продлеваем от текущей даты окончания, если срок не истёк и активен; иначе от "сейчас"
    if record["is_active"] == 1 and exp_dt and exp_dt > now:
        new_exp = exp_dt + timedelta(days=days)
    else:
        new_exp = now + timedelta(days=days)
    new_exp_iso = to_iso(new_exp)

    async with aiosqlite.connect(db_path) as db:
        await db.execute(
            """
            UPDATE users
            SET expires_at = ?,
                is_active = 1,
                revoked_at = NULL,
                revoke_reason = NULL
            WHERE id = ?;
            """,
            (new_exp_iso, record_id),
        )
        await db.commit()

    updated = await get_admin_by_record_id(db_path, record_id)
    assert updated is not None
    await add_log(
        db_path,
        owner_id,
        "admin_extended",
        {
            "user_id": updated["user_id"],
            "username": updated["username"],
            "days": days,
            "new_expires_at": new_exp_iso,
        },
    )
    return updated


async def revoke_admin(
    db_path: str,
    record_id: int,
    *,
    reason: str = "manual",
    actor_id: int | None = None,
) -> dict[str, Any] | None:
    record = await get_admin_by_record_id(db_path, record_id)
    if not record:
        return None

    now_iso = to_iso(utc_now())
    async with aiosqlite.connect(db_path) as db:
        await db.execute(
            """
            UPDATE users
            SET is_active = 0,
                revoked_at = ?,
                revoke_reason = ?
            WHERE id = ?;
            """,
            (now_iso, reason, record_id),
        )
        await db.commit()

    updated = await get_admin_by_record_id(db_path, record_id)
    assert updated is not None
    action = "admin_expired" if reason == "expired" else "admin_revoked_by_owner"
    await add_log(
        db_path,
        actor_id,
        action,
        {
            "user_id": updated["user_id"],
            "username": updated["username"],
            "reason": reason,
        },
    )
    return updated


async def delete_admin_record(db_path: str, record_id: int, owner_id: int) -> dict[str, Any] | None:
    record = await get_admin_by_record_id(db_path, record_id)
    if not record:
        return None
    async with aiosqlite.connect(db_path) as db:
        await db.execute("DELETE FROM users WHERE id = ?;", (record_id,))
        await db.commit()
    await add_log(
        db_path,
        owner_id,
        "admin_deleted_from_history",
        {"user_id": record["user_id"], "username": record["username"]},
    )
    return record


async def expire_due_admins(db_path: str) -> list[dict[str, Any]]:
    now = utc_now()
    now_iso = to_iso(now)
    expired_list: list[dict[str, Any]] = []
    async with aiosqlite.connect(db_path) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute(
            "SELECT * FROM users WHERE role = 'admin' AND is_active = 1 AND expires_at IS NOT NULL;"
        ) as cur:
            rows = await cur.fetchall()
            due = [dict(r) for r in rows if (exp := from_iso(r["expires_at"])) and exp <= now]

        for item in due:
            await db.execute(
                """
                UPDATE users
                SET is_active = 0,
                    revoked_at = ?,
                    revoke_reason = 'expired'
                WHERE id = ? AND is_active = 1;
                """,
                (now_iso, item["id"]),
            )
            await db.execute(
                "INSERT INTO logs (user_id, action, payload, created_at) VALUES (NULL, 'admin_expired', ?, ?);",
                (
                    json.dumps(
                        {
                            "user_id": item["user_id"],
                            "username": item["username"],
                            "expired_at": item["expires_at"],
                        },
                        ensure_ascii=False,
                    ),
                    now_iso,
                ),
            )
            item["is_active"] = 0
            item["revoked_at"] = now_iso
            item["revoke_reason"] = "expired"
            expired_list.append(item)

        if due:
            await db.commit()

    return expired_list


async def list_admins(db_path: str, only_active: bool = False) -> list[dict[str, Any]]:
    now = utc_now()
    async with aiosqlite.connect(db_path) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute("SELECT * FROM users WHERE role = 'admin';") as cur:
            rows = [dict(r) for r in await cur.fetchall()]

    active: list[dict[str, Any]] = []
    inactive: list[dict[str, Any]] = []
    for r in rows:
        exp_dt = from_iso(r.get("expires_at"))
        is_really_active = r["is_active"] == 1 and (exp_dt is None or exp_dt > now)
        r["_effective_active"] = is_really_active
        if is_really_active:
            active.append(r)
        else:
            inactive.append(r)

    active.sort(key=lambda x: x.get("expires_at") or "")
    inactive.sort(key=lambda x: x.get("expires_at") or "", reverse=True)
    if only_active:
        return active
    return active + inactive


async def count_active_admins(db_path: str) -> int:
    return len(await list_admins(db_path, only_active=True))


# ---------------------------------------------------------------------------
# Platforms
# ---------------------------------------------------------------------------

async def get_active_platforms(db_path: str) -> list[dict[str, Any]]:
    async with aiosqlite.connect(db_path) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute(
            "SELECT * FROM platforms WHERE is_active = 1 ORDER BY id ASC;"
        ) as cur:
            return [dict(r) for r in await cur.fetchall()]


async def add_platform(db_path: str, name: str, owner_id: int) -> tuple[bool, str]:
    clean = name.strip()
    async with aiosqlite.connect(db_path) as db:
        async with db.execute(
            "SELECT id, is_active FROM platforms WHERE LOWER(name) = LOWER(?);",
            (clean,),
        ) as cur:
            row = await cur.fetchone()
        if row:
            if row[1] == 1:
                return False, clean
            await db.execute("UPDATE platforms SET is_active = 1, name = ? WHERE id = ?;", (clean, row[0]))
        else:
            await db.execute("INSERT INTO platforms (name, is_active) VALUES (?, 1);", (clean,))
        await db.commit()
    await add_log(db_path, owner_id, "platform_added", {"name": clean})
    return True, clean


async def remove_platform(db_path: str, platform_id: int, owner_id: int) -> str | None:
    async with aiosqlite.connect(db_path) as db:
        async with db.execute("SELECT name FROM platforms WHERE id = ?;", (platform_id,)) as cur:
            row = await cur.fetchone()
            if not row:
                return None
            name = row[0]
        await db.execute("UPDATE platforms SET is_active = 0 WHERE id = ?;", (platform_id,))
        await db.commit()
    await add_log(db_path, owner_id, "platform_removed", {"name": name})
    return name


# ---------------------------------------------------------------------------
# Tasks
# ---------------------------------------------------------------------------

async def create_task(
    db_path: str,
    *,
    author_id: int,
    author_username: str | None,
    author_name: str | None,
    platform: str,
    payment: str,
    quantity: str | int,
    description: str,
    status: str = "draft",
    scheduled_at: str | None = None,
) -> dict[str, Any]:
    now_iso = to_iso(utc_now())
    clean_un = author_username.lstrip("@").strip() if author_username else None
    async with aiosqlite.connect(db_path) as db:
        cur = await db.execute(
            """
            INSERT INTO tasks (
                author_id, author_username, author_name,
                platform, payment, quantity, description,
                status, created_at, scheduled_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
            """,
            (
                author_id,
                clean_un,
                author_name,
                platform,
                payment,
                str(quantity),
                description,
                status,
                now_iso,
                scheduled_at,
            ),
        )
        task_id = int(cur.lastrowid)
        await db.commit()
    task = await get_task(db_path, task_id)
    assert task is not None
    return task


async def get_task(db_path: str, task_id: int) -> dict[str, Any] | None:
    async with aiosqlite.connect(db_path) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute("SELECT * FROM tasks WHERE id = ?;", (task_id,)) as cur:
            row = await cur.fetchone()
            return dict(row) if row else None


async def update_task_fields(
    db_path: str,
    task_id: int,
    *,
    platform: str | None = None,
    payment: str | None = None,
    quantity: str | int | None = None,
    description: str | None = None,
) -> dict[str, Any] | None:
    updates: list[str] = []
    params: list[Any] = []
    if platform is not None:
        updates.append("platform = ?")
        params.append(platform)
    if payment is not None:
        updates.append("payment = ?")
        params.append(payment)
    if quantity is not None:
        updates.append("quantity = ?")
        params.append(str(quantity))
    if description is not None:
        updates.append("description = ?")
        params.append(description)
    if not updates:
        return await get_task(db_path, task_id)

    params.append(task_id)
    async with aiosqlite.connect(db_path) as db:
        await db.execute(f"UPDATE tasks SET {', '.join(updates)} WHERE id = ?;", params)
        await db.commit()
    return await get_task(db_path, task_id)


async def mark_task_published(
    db_path: str,
    task_id: int,
    *,
    channel_id: str,
    channel_message_id: int,
    post_url: str | None,
    auto_close_minutes: int,
) -> dict[str, Any]:
    now = utc_now()
    now_iso = to_iso(now)
    close_iso = to_iso(now + timedelta(minutes=auto_close_minutes))
    async with aiosqlite.connect(db_path) as db:
        await db.execute(
            """
            UPDATE tasks
            SET status = 'published',
                channel_id = ?,
                channel_message_id = ?,
                post_url = ?,
                published_at = ?,
                close_at = ?
            WHERE id = ?;
            """,
            (channel_id, channel_message_id, post_url, now_iso, close_iso, task_id),
        )
        await db.commit()
    task = await get_task(db_path, task_id)
    assert task is not None
    await add_log(
        db_path,
        task["author_id"],
        "task_published",
        {
            "task_id": task_id,
            "platform": task["platform"],
            "payment": task["payment"],
            "quantity": task["quantity"],
            "post_url": post_url,
        },
    )
    return task


async def mark_task_closed(
    db_path: str,
    task_id: int,
    *,
    reason: str = "manual",
    actor_id: int | None = None,
) -> dict[str, Any] | None:
    now_iso = to_iso(utc_now())
    async with aiosqlite.connect(db_path) as db:
        await db.execute(
            """
            UPDATE tasks
            SET status = 'closed',
                closed_at = ?,
                close_reason = ?
            WHERE id = ?;
            """,
            (now_iso, reason, task_id),
        )
        await db.commit()
    task = await get_task(db_path, task_id)
    if task:
        action = "task_closed_auto" if reason == "auto" else "task_closed_manual"
        await add_log(
            db_path,
            actor_id,
            action,
            {"task_id": task_id, "platform": task["platform"], "reason": reason},
        )
    return task


async def mark_task_deleted(db_path: str, task_id: int, actor_id: int) -> None:
    async with aiosqlite.connect(db_path) as db:
        await db.execute("UPDATE tasks SET status = 'deleted' WHERE id = ?;", (task_id,))
        await db.commit()
    await add_log(db_path, actor_id, "task_deleted", {"task_id": task_id})


async def mark_task_cancelled(db_path: str, task_id: int, actor_id: int | None, reason: str = "cancelled") -> None:
    async with aiosqlite.connect(db_path) as db:
        await db.execute("UPDATE tasks SET status = 'cancelled' WHERE id = ?;", (task_id,))
        await db.commit()
    await add_log(db_path, actor_id, "task_cancelled", {"task_id": task_id, "reason": reason})


async def get_last_published_task(db_path: str) -> dict[str, Any] | None:
    async with aiosqlite.connect(db_path) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute(
            "SELECT * FROM tasks WHERE published_at IS NOT NULL ORDER BY published_at DESC LIMIT 1;"
        ) as cur:
            row = await cur.fetchone()
            return dict(row) if row else None


async def get_next_available_publish_time(
    db_path: str,
    interval_minutes: int,
    for_time: datetime | None = None,
) -> tuple[bool, datetime]:
    """
    Проверяет, можно ли публиковать в указанный момент `for_time` (по умолчанию сейчас)
    с учётом интервала `interval_minutes` между постами.
    Возвращает (is_allowed_at_for_time, earliest_allowed_utc_datetime).
    """
    now = utc_now()
    target = for_time or now
    if interval_minutes <= 0:
        return True, target

    delta = timedelta(minutes=interval_minutes)
    occupied: list[datetime] = []

    last_pub = await get_last_published_task(db_path)
    if last_pub and last_pub.get("published_at"):
        pub_dt = from_iso(last_pub["published_at"])
        if pub_dt:
            occupied.append(pub_dt)

    if for_time is not None:
        # Для отложенной публикации также учитываем уже запланированные посты
        async with aiosqlite.connect(db_path) as db:
            async with db.execute(
                "SELECT scheduled_at FROM tasks WHERE status = 'scheduled' AND scheduled_at IS NOT NULL;"
            ) as cur:
                for (sched_iso,) in await cur.fetchall():
                    dt = from_iso(sched_iso)
                    if dt:
                        occupied.append(dt)

    occupied.sort()

    def _conflicts(candidate: datetime) -> datetime | None:
        for t in occupied:
            if abs((candidate - t).total_seconds()) < interval_minutes * 60:
                return t + delta
        return None

    conflict_until = _conflicts(target)
    if conflict_until is None:
        return True, target

    candidate = max(target, conflict_until)
    for _ in range(50):
        next_c = _conflicts(candidate)
        if next_c is None:
            break
        candidate = next_c
    return False, candidate


async def get_due_scheduled_tasks(db_path: str) -> list[dict[str, Any]]:
    now = utc_now()
    async with aiosqlite.connect(db_path) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute(
            "SELECT * FROM tasks WHERE status = 'scheduled' AND scheduled_at IS NOT NULL ORDER BY scheduled_at ASC;"
        ) as cur:
            rows = [dict(r) for r in await cur.fetchall()]
    return [r for r in rows if (dt := from_iso(r["scheduled_at"])) and dt <= now]


async def get_due_auto_close_tasks(db_path: str) -> list[dict[str, Any]]:
    now = utc_now()
    async with aiosqlite.connect(db_path) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute(
            "SELECT * FROM tasks WHERE status = 'published' AND close_at IS NOT NULL ORDER BY close_at ASC;"
        ) as cur:
            rows = [dict(r) for r in await cur.fetchall()]
    return [r for r in rows if (dt := from_iso(r["close_at"])) and dt <= now]


async def get_user_tasks(
    db_path: str,
    author_id: int | None = None,
    limit: int = 12,
) -> list[dict[str, Any]]:
    async with aiosqlite.connect(db_path) as db:
        db.row_factory = aiosqlite.Row
        if author_id is not None:
            query = (
                "SELECT * FROM tasks WHERE author_id = ? AND status IN ('published', 'scheduled', 'closed') "
                "ORDER BY id DESC LIMIT ?;"
            )
            params: tuple[Any, ...] = (author_id, limit)
        else:
            query = (
                "SELECT * FROM tasks WHERE status IN ('published', 'scheduled', 'closed') "
                "ORDER BY id DESC LIMIT ?;"
            )
            params = (limit,)
        async with db.execute(query, params) as cur:
            return [dict(r) for r in await cur.fetchall()]


async def get_recent_publications(db_path: str, limit: int = 15) -> list[dict[str, Any]]:
    async with aiosqlite.connect(db_path) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute(
            "SELECT * FROM tasks WHERE published_at IS NOT NULL ORDER BY published_at DESC LIMIT ?;",
            (limit,),
        ) as cur:
            return [dict(r) for r in await cur.fetchall()]


async def get_publication_stats(
    db_path: str,
    tz: tzinfo,
    days: int = 7,
) -> dict[str, Any]:
    """
    Возвращает статистику публикаций за последние `days` дней (включая сегодня)
    в локальном часовом поясе:
      - today_date: 'DD.MM.YYYY'
      - today_by_author: list[(label, count)]
      - daily: list[{'date': 'DD.MM.YYYY', 'total': int, 'by_author': list[(label, count)]}]
      - week_by_author: list[(label, count)]
      - week_total: int
    """
    now_local = utc_now().astimezone(tz)
    today_date = now_local.date()
    start_date = today_date - timedelta(days=days - 1)
    start_utc = datetime(start_date.year, start_date.month, start_date.day, tzinfo=tz).astimezone(
        utc_now().tzinfo
    )

    async with aiosqlite.connect(db_path) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute(
            """
            SELECT author_id, author_username, published_at
            FROM tasks
            WHERE published_at IS NOT NULL AND published_at >= ?
            ORDER BY published_at DESC;
            """,
            (to_iso(start_utc),),
        ) as cur:
            rows = [dict(r) for r in await cur.fetchall()]

    # Словарь день -> {author_key: count}
    author_labels: dict[int, str] = {}
    daily_counts: dict[str, dict[int, int]] = {}
    week_counts: dict[int, int] = {}

    for offset in range(days):
        d = today_date - timedelta(days=offset)
        daily_counts[d.strftime("%d.%m.%Y")] = {}

    for r in rows:
        pub_dt = from_iso(r["published_at"])
        if not pub_dt:
            continue
        local_day = pub_dt.astimezone(tz).date()
        if local_day < start_date or local_day > today_date:
            continue
        day_str = local_day.strftime("%d.%m.%Y")
        aid = int(r["author_id"])
        un = r.get("author_username")
        if aid not in author_labels or un:
            author_labels[aid] = f"@{un}" if un else f"ID:{aid}"
        daily_counts.setdefault(day_str, {})
        daily_counts[day_str][aid] = daily_counts[day_str].get(aid, 0) + 1
        week_counts[aid] = week_counts.get(aid, 0) + 1

    daily_list = []
    for offset in range(days):
        d = today_date - timedelta(days=offset)
        day_str = d.strftime("%d.%m.%Y")
        counts_map = daily_counts.get(day_str, {})
        sorted_authors = sorted(
            [(author_labels[aid], cnt) for aid, cnt in counts_map.items()],
            key=lambda x: (-x[1], x[0]),
        )
        daily_list.append(
            {
                "date": day_str,
                "total": sum(counts_map.values()),
                "by_author": sorted_authors,
            }
        )

    week_by_author = sorted(
        [(author_labels[aid], cnt) for aid, cnt in week_counts.items()],
        key=lambda x: (-x[1], x[0]),
    )

    today_str = today_date.strftime("%d.%m.%Y")
    today_entry = daily_list[0] if daily_list else {"date": today_str, "total": 0, "by_author": []}
    return {
        "today_date": today_str,
        "today_total": today_entry["total"],
        "today_by_author": today_entry["by_author"],
        "daily": daily_list,
        "week_by_author": week_by_author,
        "week_total": sum(week_counts.values()),
    }


# ---------------------------------------------------------------------------
# "Не могу писать" deduplication
# ---------------------------------------------------------------------------

async def record_cant_write_request(
    db_path: str,
    task_id: int,
    executor_id: int,
    executor_username: str | None,
    dedup_minutes: int = 10,
) -> bool:
    """Возвращает True если запрос новый, False если уже отправлялся недавно."""
    now = utc_now()
    cutoff_iso = to_iso(now - timedelta(minutes=dedup_minutes))
    async with aiosqlite.connect(db_path) as db:
        async with db.execute(
            """
            SELECT id FROM cant_write_requests
            WHERE task_id = ? AND executor_id = ? AND created_at >= ?
            LIMIT 1;
            """,
            (task_id, executor_id, cutoff_iso),
        ) as cur:
            if await cur.fetchone():
                return False

        await db.execute(
            """
            INSERT INTO cant_write_requests (task_id, executor_id, executor_username, created_at)
            VALUES (?, ?, ?, ?);
            """,
            (task_id, executor_id, executor_username, to_iso(now)),
        )
        await db.commit()
    return True
