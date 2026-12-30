import logging
import time
from collections import defaultdict, deque
from dataclasses import dataclass
from typing import Any

from aiogram import Bot
from aiogram.exceptions import TelegramAPIError, TelegramBadRequest, TelegramForbiddenError
from aiogram.types import User

import database as db
from config import Config
from keyboards import cant_write_admin_notify_kb, channel_active_post_kb, channel_closed_post_kb
from texts import (
    DEFAULT_CLOSED_TEMPLATE,
    DEFAULT_POST_TEMPLATE,
    TEXTS,
    esc,
    from_iso,
    render_task_post,
    utc_now,
)

logger = logging.getLogger("tasks_bot.services")


@dataclass
class AccessResult:
    allowed: bool
    role: str  # "owner" | "admin" | "expired" | "denied"
    admin_record: dict[str, Any] | None = None


async def check_user_access(config: Config, user: User | None) -> AccessResult:
    """
    Проверяет доступ перед /start и каждым действием.
    Синхронизирует @username/user_id и в реальном времени снимает просроченную админку.
    """
    if user is None:
        return AccessResult(allowed=False, role="denied")

    if config.is_owner(user.id):
        return AccessResult(allowed=True, role="owner")

    record = await db.sync_admin_identity(
        config.db_path,
        user_id=user.id,
        username=user.username,
        full_name=user.full_name,
    )
    if record is None:
        return AccessResult(allowed=False, role="denied")

    if record["is_active"] != 1:
        return AccessResult(allowed=False, role="expired", admin_record=record)

    exp_dt = from_iso(record.get("expires_at"))
    if exp_dt is not None and exp_dt <= utc_now():
        updated = await db.revoke_admin(
            config.db_path,
            record["id"],
            reason="expired",
            actor_id=None,
        )
        return AccessResult(allowed=False, role="expired", admin_record=updated)

    return AccessResult(allowed=True, role="admin", admin_record=record)


def access_denied_text(config: Config, access: AccessResult) -> str:
    key = "access_expired" if access.role == "expired" else "access_denied"
    return TEXTS[key].format(contact=esc(config.access_contact))


class TaskRateLimiter:
    """Защита от спама: ограничение на количество создаваемых заданий в минуту."""

    def __init__(self, max_per_minute: int = 5) -> None:
        self.max_per_minute = max_per_minute
        self._hits: dict[int, deque[float]] = defaultdict(deque)

    def check_and_record(self, user_id: int) -> bool:
        now = time.monotonic()
        window = self._hits[user_id]
        while window and now - window[0] > 60.0:
            window.popleft()
        if len(window) >= self.max_per_minute:
            return False
        window.append(now)
        return True


def build_post_url(chat_id: int | str, chat_username: str | None, message_id: int) -> str | None:
    if chat_username:
        return f"https://t.me/{chat_username.lstrip('@')}/{message_id}"
    s = str(chat_id)
    if s.startswith("-100") and len(s) > 4:
        return f"https://t.me/c/{s[4:]}/{message_id}"
    return None


async def get_channel_id(config: Config) -> str | None:
    ch = await db.get_setting(config.db_path, "channel_id", "")
    return ch.strip() or config.default_channel_id


async def inspect_channel(bot: Bot, channel_id: str | None) -> tuple[str, str, bool]:
    """
    Возвращает (channel_info_html, perms_info_html, can_post).
    """
    if not channel_id:
        return "<i>не задан</i>", "<i>недоступно</i>", False

    try:
        chat = await bot.get_chat(channel_id)
    except TelegramAPIError as exc:
        return f"<code>{esc(channel_id)}</code>", f"❌ Ошибка доступа: <code>{esc(exc)}</code>", False

    title = esc(chat.title or str(channel_id))
    if chat.username:
        info = f"<b>{title}</b> (@{esc(chat.username)}, <code>{chat.id}</code>)"
    else:
        info = f"<b>{title}</b> (<code>{chat.id}</code>)"

    try:
        me = await bot.get_me()
        member = await bot.get_chat_member(chat.id, me.id)
        status = getattr(member, "status", "")
        can_post_messages = getattr(member, "can_post_messages", None)
        can_edit_messages = getattr(member, "can_edit_messages", None)
        if status in ("administrator", "creator"):
            if can_post_messages is False:
                return info, "⚠️ Бот — админ, но нет права публикации постов", False
            if can_edit_messages is False:
                return info, "⚠️ Нет права редактирования (нужно для автозакрытия постов)", True
            return info, "✅ Бот является администратором (публикация и закрытие доступны)", True
        return info, f"❌ Бот не администратор канала (статус: {esc(status)})", False
    except TelegramAPIError as exc:
        return info, f"⚠️ Не удалось проверить права: <code>{esc(exc)}</code>", False


def _build_respond_url(
    author_id: int,
    author_username: str | None,
    bot_username: str | None,
    task_id: int,
    force_bot_fallback: bool = False,
) -> str:
    if not force_bot_fallback:
        if author_username:
            return f"https://t.me/{author_username.lstrip('@')}"
        return f"tg://user?id={author_id}"
    if bot_username:
        return f"https://t.me/{bot_username}?start=cw_{task_id}"
    return f"tg://user?id={author_id}"


async def render_post_for_task(config: Config, task: dict[str, Any]) -> str:
    template = await db.get_setting(config.db_path, "post_template", DEFAULT_POST_TEMPLATE)
    footer = await db.get_setting(config.db_path, "post_footer", "")
    return render_task_post(
        template=template,
        platform=task["platform"],
        payment=task["payment"],
        quantity=task["quantity"],
        description=task["description"],
        footer=footer,
    )


async def publish_task_to_channel(
    bot: Bot,
    config: Config,
    bot_username: str | None,
    task: dict[str, Any],
) -> tuple[bool, dict[str, Any] | str]:
    """
    Публикует задание в канал, сохраняет channel_message_id и close_at (+90 мин).
    Возвращает (True, updated_task) либо (False, error_text).
    """
    channel_id = await get_channel_id(config)
    if not channel_id:
        return False, TEXTS["err_no_channel"]

    text = await render_post_for_task(config, task)
    respond_url = _build_respond_url(
        author_id=task["author_id"],
        author_username=task.get("author_username"),
        bot_username=bot_username,
        task_id=task["id"],
    )
    kb = channel_active_post_kb(task_id=task["id"], respond_url=respond_url)

    try:
        sent = await bot.send_message(
            chat_id=channel_id,
            text=text,
            reply_markup=kb,
            disable_web_page_preview=True,
        )
    except TelegramBadRequest as exc:
        # Если у админа нет @username и Telegram отклонил tg://user?id=... (privacy), делаем fallback
        if "BUTTON_USER_PRIVACY_RESTRICTED" in str(exc) or "url" in str(exc).lower():
            fallback_url = _build_respond_url(
                author_id=task["author_id"],
                author_username=None,
                bot_username=bot_username,
                task_id=task["id"],
                force_bot_fallback=True,
            )
            kb = channel_active_post_kb(task_id=task["id"], respond_url=fallback_url)
            try:
                sent = await bot.send_message(
                    chat_id=channel_id,
                    text=text,
                    reply_markup=kb,
                    disable_web_page_preview=True,
                )
            except TelegramAPIError as exc2:
                logger.error("Ошибка публикации задания #%s: %s", task["id"], exc2)
                return False, TEXTS["err_channel_publish"].format(error=esc(exc2))
        else:
            logger.error("Ошибка публикации задания #%s: %s", task["id"], exc)
            return False, TEXTS["err_channel_publish"].format(error=esc(exc))
    except TelegramAPIError as exc:
        logger.error("Ошибка публикации задания #%s: %s", task["id"], exc)
        return False, TEXTS["err_channel_publish"].format(error=esc(exc))

    post_url = build_post_url(sent.chat.id, sent.chat.username, sent.message_id)
    auto_close_minutes = await db.get_auto_close_minutes(config.db_path, config.auto_close_minutes)
    updated = await db.mark_task_published(
        config.db_path,
        task["id"],
        channel_id=str(sent.chat.id),
        channel_message_id=sent.message_id,
        post_url=post_url,
        auto_close_minutes=auto_close_minutes,
    )
    return True, updated


async def close_task_in_channel(
    bot: Bot,
    config: Config,
    task: dict[str, Any],
    *,
    reason: str = "manual",
    actor_id: int | None = None,
) -> tuple[bool, str | None]:
    """
    Закрывает пост в канале: меняет текст на закрытый шаблон (скриншот 2) и 3 кнопки.
    """
    if task["status"] == "closed":
        return False, TEXTS["task_already_closed"].format(task_id=task["id"])

    closed_text = await db.get_setting(config.db_path, "closed_template", DEFAULT_CLOSED_TEMPLATE)
    kb = channel_closed_post_kb(config)

    ch_id = task.get("channel_id")
    msg_id = task.get("channel_message_id")
    if ch_id and msg_id:
        try:
            await bot.edit_message_text(
                chat_id=ch_id,
                message_id=msg_id,
                text=closed_text,
                reply_markup=kb,
                disable_web_page_preview=True,
            )
        except TelegramBadRequest as exc:
            err_lower = str(exc).lower()
            if "message is not modified" in err_lower or "message to edit not found" in err_lower:
                logger.warning("Пост задания #%s уже изменён/удалён в канале: %s", task["id"], exc)
            else:
                logger.error("Не удалось закрыть пост #%s в канале: %s", task["id"], exc)
                if reason == "manual":
                    return False, f"❌ Не удалось обновить пост в канале: <code>{esc(exc)}</code>"
        except TelegramAPIError as exc:
            logger.error("Ошибка API при закрытии поста #%s: %s", task["id"], exc)
            if reason == "manual":
                return False, f"❌ Ошибка Telegram при закрытии поста: <code>{esc(exc)}</code>"

    await db.mark_task_closed(config.db_path, task["id"], reason=reason, actor_id=actor_id)
    return True, None


async def update_published_task_in_channel(
    bot: Bot,
    config: Config,
    bot_username: str | None,
    task: dict[str, Any],
) -> tuple[bool, str | None]:
    if task["status"] != "published" or not task.get("channel_id") or not task.get("channel_message_id"):
        return True, None

    text = await render_post_for_task(config, task)
    respond_url = _build_respond_url(
        author_id=task["author_id"],
        author_username=task.get("author_username"),
        bot_username=bot_username,
        task_id=task["id"],
    )
    kb = channel_active_post_kb(task_id=task["id"], respond_url=respond_url)

    try:
        await bot.edit_message_text(
            chat_id=task["channel_id"],
            message_id=task["channel_message_id"],
            text=text,
            reply_markup=kb,
            disable_web_page_preview=True,
        )
        return True, None
    except TelegramBadRequest as exc:
        if "message is not modified" in str(exc).lower():
            return True, None
        return False, f"❌ Не удалось обновить пост в канале: <code>{esc(exc)}</code>"
    except TelegramAPIError as exc:
        return False, f"❌ Ошибка Telegram при обновлении поста: <code>{esc(exc)}</code>"


async def delete_task_from_channel(
    bot: Bot,
    config: Config,
    task: dict[str, Any],
    actor_id: int,
) -> tuple[bool, str | None]:
    if task["status"] == "published" and task.get("channel_id") and task.get("channel_message_id"):
        try:
            await bot.delete_message(chat_id=task["channel_id"], message_id=task["channel_message_id"])
        except TelegramBadRequest as exc:
            if "message to delete not found" not in str(exc).lower():
                logger.warning("Не удалось удалить сообщение #%s из канала: %s", task["id"], exc)
        except TelegramAPIError as exc:
            logger.warning("Ошибка удаления сообщения #%s: %s", task["id"], exc)

    await db.mark_task_deleted(config.db_path, task["id"], actor_id=actor_id)
    return True, None


async def safe_notify_user(
    bot: Bot,
    user_id: int | None,
    text: str,
    reply_markup: Any = None,
) -> bool:
    if not user_id:
        return False
    try:
        await bot.send_message(chat_id=user_id, text=text, reply_markup=reply_markup)
        return True
    except (TelegramForbiddenError, TelegramBadRequest, TelegramAPIError) as exc:
        logger.debug("Не удалось уведомить пользователя %s: %s", user_id, exc)
        return False


async def send_cant_write_notification(
    spamblock_bot: Bot | None,
    admin_bot: Bot | None,
    config: Config,
    task: dict[str, Any],
    executor: Any,
) -> tuple[bool, bool]:
    """
    Обрабатывает отклик «Не могу писать» (спамблок) и отправляет уведомление
    автору задания строго через @aqua_spamblock_bot (spamblock_bot).
    Возвращает (is_new_request, delivered_via_spamblock_bot).
    """
    is_new = await db.record_cant_write_request(
        config.db_path,
        task_id=task["id"],
        executor_id=executor.id,
        executor_username=executor.username,
    )
    if not is_new:
        return False, True

    name_raw = executor.full_name or "Пользователь"
    name_link = f'<a href="tg://user?id={executor.id}">{esc(name_raw)}</a>'
    if executor.username:
        exec_display = f"{name_link} (@{esc(executor.username)}, ID: <code>{executor.id}</code>)"
    else:
        exec_display = f"{name_link} (ID: <code>{executor.id}</code>, без @username)"

    notify_text = TEXTS["cw_notify_admin"].format(
        task_id=task["id"],
        platform=esc(task["platform"]),
        payment=esc(task["payment"]),
        executor_display=exec_display,
    )
    kb = cant_write_admin_notify_kb(executor.id, executor.username)

    delivered = False
    target_bot = spamblock_bot
    if target_bot is not None:
        try:
            await target_bot.send_message(
                chat_id=task["author_id"],
                text=notify_text,
                reply_markup=kb,
            )
            delivered = True
        except TelegramBadRequest as exc:
            # Если у исполнителя скрыт профиль (BUTTON_USER_PRIVACY_RESTRICTED), отправляем без URL-кнопки
            if "privacy" in str(exc).lower() or "url" in str(exc).lower():
                try:
                    await target_bot.send_message(
                        chat_id=task["author_id"],
                        text=notify_text,
                    )
                    delivered = True
                except TelegramAPIError as exc2:
                    logger.warning(
                        "Не удалось отправить spamblock-уведомление админу %s: %s",
                        task["author_id"],
                        exc2,
                    )
            else:
                logger.warning(
                    "Ошибка spamblock-уведомления админу %s: %s",
                    task["author_id"],
                    exc,
                )
        except TelegramForbiddenError:
            logger.warning(
                "Админ %s не запустил @%s — доставка невозможна",
                task["author_id"],
                config.spamblock_bot_username,
            )
        except TelegramAPIError as exc:
            logger.warning(
                "Ошибка API при отправке spamblock-уведомления админу %s: %s",
                task["author_id"],
                exc,
            )

    if not delivered and admin_bot is not None:
        # Напоминаем админу один раз нажать /start в @aqua_spamblock_bot
        await safe_notify_user(
            admin_bot,
            task["author_id"],
            TEXTS["cw_admin_start_spamblock_hint"].format(
                task_id=task["id"],
                spamblock_bot=esc(config.spamblock_bot_username),
            ),
        )

    await db.add_log(
        config.db_path,
        executor.id,
        "cant_write_request",
        {
            "task_id": task["id"],
            "author_id": task["author_id"],
            "executor_username": executor.username,
            "delivered_via_spamblock_bot": delivered,
        },
    )
    return True, delivered
