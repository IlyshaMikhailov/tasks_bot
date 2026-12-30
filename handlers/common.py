import logging

from aiogram import Bot, F, Router
from aiogram.exceptions import TelegramBadRequest
from aiogram.filters import Command, CommandObject, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message

import database as db
from config import Config
from keyboards import admin_main_menu_kb, owner_main_menu_kb
from services import (
    access_denied_text,
    check_user_access,
    get_channel_id,
    send_cant_write_notification,
)
from texts import (
    TEXTS,
    esc,
    fmt_dt,
    fmt_duration,
    fmt_time,
    utc_now,
)

logger = logging.getLogger("tasks_bot.common")
router = Router(name="common")


async def render_main_menu(
    config: Config,
    role: str,
    admin_record: dict | None,
    has_username: bool,
) -> tuple[str, object]:
    interval = await db.get_post_interval_minutes(config.db_path, config.post_interval_minutes)
    auto_close = await db.get_auto_close_minutes(config.db_path, config.auto_close_minutes)

    if role == "owner":
        ch_id = await get_channel_id(config)
        ch_display = f"<code>{esc(ch_id)}</code>" if ch_id else "<i>не настроен</i>"
        active_admins = await db.count_active_admins(config.db_path)
        text = TEXTS["owner_menu"].format(
            channel_display=ch_display,
            active_admins=active_admins,
            interval=interval,
            auto_close=auto_close,
        )
        return text, owner_main_menu_kb()

    exp_str = fmt_dt(admin_record.get("expires_at") if admin_record else None, config.tz)
    allowed_now, next_dt = await db.get_next_available_publish_time(
        config.db_path, interval
    )
    cooldown_note = ""
    if not allowed_now:
        rem_sec = int((next_dt - utc_now()).total_seconds())
        cooldown_note = TEXTS["cooldown_active_note"].format(
            remaining=fmt_duration(rem_sec),
            next_time=fmt_time(next_dt, config.tz),
        )
    if not has_username:
        cooldown_note += TEXTS["no_username_warning"]

    text = TEXTS["admin_menu"].format(
        expires_at=exp_str,
        interval=interval,
        spamblock_bot=esc(config.spamblock_bot_username),
        cooldown_note=cooldown_note,
    )
    return text, admin_main_menu_kb()


# ---------------------------------------------------------------------------
# Кнопка в канале «Не могу писать» (доступна всем подписчикам канала!)
# ---------------------------------------------------------------------------

@router.callback_query(F.data.startswith("cw:"))
async def cb_cant_write_channel(
    callback: CallbackQuery,
    config: Config,
    spamblock_bot: Bot | None = None,
) -> None:
    raw_id = (callback.data or "").split(":", 1)[1]
    if not raw_id.isdigit():
        await callback.answer("Некорректный идентификатор задания.", show_alert=True)
        return

    task_id = int(raw_id)
    task = await db.get_task(config.db_path, task_id)
    if not task or task["status"] != "published":
        await callback.answer(TEXTS["cw_task_closed"], show_alert=True)
        return

    # Уведомление админу уходит СТРОГО через @aqua_spamblock_bot (spamblock_bot)
    is_new, _ = await send_cant_write_notification(
        spamblock_bot=spamblock_bot,
        admin_bot=callback.bot,
        config=config,
        task=task,
        executor=callback.from_user,
    )
    if is_new:
        await callback.answer(TEXTS["cw_channel_alert_sent"], show_alert=True)
    else:
        await callback.answer(TEXTS["cw_channel_alert_duplicate"], show_alert=True)


# ---------------------------------------------------------------------------
# /start и /cancel
# ---------------------------------------------------------------------------

@router.message(CommandStart())
async def cmd_start(
    message: Message,
    command: CommandObject,
    state: FSMContext,
    config: Config,
    spamblock_bot: Bot | None = None,
) -> None:
    await state.clear()

    payload = (command.args or "").strip()
    if payload.startswith("cw_"):
        raw_id = payload[3:]
        if raw_id.isdigit():
            task = await db.get_task(config.db_path, int(raw_id))
            if not task or task["status"] != "published":
                await message.answer(TEXTS["cw_task_closed"])
                return
            is_new, _ = await send_cant_write_notification(
                spamblock_bot=spamblock_bot,
                admin_bot=message.bot,
                config=config,
                task=task,
                executor=message.from_user,
            )
            if is_new:
                await message.answer(TEXTS["cw_sent_to_executor"])
            else:
                await message.answer(TEXTS["cw_duplicate_executor"])
            return

    access = await check_user_access(config, message.from_user)
    if not access.allowed:
        await message.answer(access_denied_text(config, access))
        return

    text, kb = await render_main_menu(
        config,
        role=access.role,
        admin_record=access.admin_record,
        has_username=bool(message.from_user and message.from_user.username),
    )
    await message.answer(text, reply_markup=kb)


@router.message(Command("cancel"))
async def cmd_cancel(message: Message, state: FSMContext, config: Config) -> None:
    await state.clear()
    access = await check_user_access(config, message.from_user)
    if not access.allowed:
        await message.answer(access_denied_text(config, access))
        return

    text, kb = await render_main_menu(
        config,
        role=access.role,
        admin_record=access.admin_record,
        has_username=bool(message.from_user and message.from_user.username),
    )
    await message.answer(f"↩️ Действие отменено.\n\n{text}", reply_markup=kb)


@router.callback_query(F.data == "menu:main")
async def cb_main_menu(callback: CallbackQuery, state: FSMContext, config: Config) -> None:
    await state.clear()
    access = await check_user_access(config, callback.from_user)
    if not access.allowed:
        await callback.answer(access_denied_text(config, access), show_alert=True)
        return

    text, kb = await render_main_menu(
        config,
        role=access.role,
        admin_record=access.admin_record,
        has_username=bool(callback.from_user and callback.from_user.username),
    )
    try:
        await callback.message.edit_text(text, reply_markup=kb)
    except TelegramBadRequest:
        await callback.message.answer(text, reply_markup=kb)
    await callback.answer()
