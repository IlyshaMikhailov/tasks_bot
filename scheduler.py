import asyncio
import logging

from aiogram import Bot

import database as db
from config import Config
from keyboards import task_manage_kb
from services import close_task_in_channel, publish_task_to_channel, safe_notify_user
from texts import TEXTS, esc, fmt_time, from_iso, utc_now

logger = logging.getLogger("tasks_bot.scheduler")


async def run_expire_admins_once(bot: Bot, config: Config) -> int:
    expired = await db.expire_due_admins(config.db_path)
    for admin in expired:
        logger.info(
            "Автоматически снята админка (срок истёк): user_id=%s username=%s",
            admin.get("user_id"),
            admin.get("username"),
        )
        await safe_notify_user(
            bot,
            admin.get("user_id"),
            TEXTS["admin_expired_notify"].format(contact=esc(config.access_contact)),
        )
    return len(expired)


async def run_auto_close_once(bot: Bot, config: Config) -> int:
    due_tasks = await db.get_due_auto_close_tasks(config.db_path)
    closed_count = 0
    for task in due_tasks:
        ok, err = await close_task_in_channel(
            bot,
            config,
            task,
            reason="auto",
            actor_id=None,
        )
        if ok:
            closed_count += 1
            pub_dt = from_iso(task.get("published_at"))
            close_dt = from_iso(task.get("close_at"))
            if pub_dt and close_dt:
                elapsed_min = max(1, round((close_dt - pub_dt).total_seconds() / 60))
            else:
                elapsed_min = await db.get_auto_close_minutes(config.db_path, config.auto_close_minutes)
            logger.info("Задание #%s автоматически закрыто (%s мин).", task["id"], elapsed_min)
            await safe_notify_user(
                bot,
                task["author_id"],
                TEXTS["task_closed_auto_notify"].format(
                    task_id=task["id"],
                    platform=esc(task["platform"]),
                    auto_close=elapsed_min,
                ),
            )
        else:
            logger.warning("Не удалось автозакрыть задание #%s: %s", task["id"], err)
    return closed_count


async def run_scheduled_publish_once(
    bot: Bot,
    config: Config,
    bot_username: str | None,
) -> int:
    due_tasks = await db.get_due_scheduled_tasks(config.db_path)
    if not due_tasks:
        return 0

    published_count = 0
    for task in due_tasks:
        # Проверяем, что автор всё ещё имеет активный доступ
        author_id = int(task["author_id"])
        if not config.is_owner(author_id):
            admin_rec = await db.find_admin_record(config.db_path, user_id=author_id)
            exp_dt = from_iso(admin_rec.get("expires_at")) if admin_rec else None
            still_active = bool(
                admin_rec
                and admin_rec["is_active"] == 1
                and (exp_dt is None or exp_dt > utc_now())
            )
            if not still_active:
                await db.mark_task_cancelled(
                    config.db_path,
                    task["id"],
                    actor_id=None,
                    reason="author_access_expired",
                )
                await safe_notify_user(
                    bot,
                    author_id,
                    f"⚠️ Отложенное задание #{task['id']} отменено, так как срок действия вашей админки истёк.",
                )
                continue

        # Проверяем соблюдение интервала между постами
        interval_minutes = await db.get_post_interval_minutes(
            config.db_path, config.post_interval_minutes
        )
        allowed_now, _ = await db.get_next_available_publish_time(
            config.db_path, interval_minutes
        )
        if not allowed_now:
            break

        ok, result = await publish_task_to_channel(bot, config, bot_username, task)
        if ok and isinstance(result, dict):
            published_count += 1
            auto_close_minutes = await db.get_auto_close_minutes(
                config.db_path, config.auto_close_minutes
            )
            logger.info("Отложенное задание #%s опубликовано по расписанию.", task["id"])
            link_line = (
                f'🔗 Ссылка на пост: <a href="{esc(result["post_url"])}">открыть в канале</a>\n'
                if result.get("post_url")
                else ""
            )
            await safe_notify_user(
                bot,
                author_id,
                TEXTS["published_success"].format(
                    task_id=result["id"],
                    link_line=link_line,
                    auto_close=auto_close_minutes,
                    close_at=fmt_time(result.get("close_at"), config.tz),
                ),
                reply_markup=task_manage_kb(result),
            )
            # После публикации действует интервал — следующие задачи опубликуются позже
            if interval_minutes > 0:
                break
        else:
            logger.error("Ошибка публикации отложенного задания #%s: %s", task["id"], result)
            await db.mark_task_cancelled(
                config.db_path,
                task["id"],
                actor_id=None,
                reason="scheduled_publish_failed",
            )
            await safe_notify_user(
                bot,
                author_id,
                f"❌ Не удалось опубликовать отложенное задание #{task['id']}.\n\n{result}",
            )

    return published_count


async def scheduler_loop(
    bot: Bot,
    config: Config,
    bot_username: str | None,
) -> None:
    logger.info(
        "Фоновый планировщик запущен (интервал проверки: %s сек, интервал постов: %s мин, автозакрытие: %s мин)",
        config.scheduler_tick_seconds,
        config.post_interval_minutes,
        config.auto_close_minutes,
    )
    while True:
        try:
            await run_expire_admins_once(bot, config)
        except Exception:
            logger.exception("Ошибка в задаче проверки сроков админок")

        try:
            await run_auto_close_once(bot, config)
        except Exception:
            logger.exception("Ошибка в задаче автозакрытия постов")

        try:
            await run_scheduled_publish_once(bot, config, bot_username)
        except Exception:
            logger.exception("Ошибка в задаче отложенной публикации")

        await asyncio.sleep(config.scheduler_tick_seconds)
