import logging
import re

from aiogram import Bot, F, Router
from aiogram.exceptions import TelegramAPIError, TelegramBadRequest
from aiogram.filters import Command, CommandObject
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message

import database as db
from config import Config
from keyboards import (
    admins_list_kb,
    autoclose_presets_kb,
    cancel_kb,
    channel_manage_kb,
    interval_presets_kb,
    logs_tabs_kb,
    owner_main_menu_kb,
    pick_admin_for_delete_history_kb,
    pick_admin_for_extend_kb,
    pick_admin_for_revoke_kb,
    platforms_manage_kb,
    revoke_confirm_kb,
)
from services import get_channel_id, inspect_channel, safe_notify_user
from states import OwnerStates
from texts import (
    DEFAULT_POST_TEMPLATE,
    TEXTS,
    esc,
    fmt_admin_label,
    fmt_dt,
)

logger = logging.getLogger("tasks_bot.owner")
router = Router(name="owner")

USERNAME_RE = re.compile(r"^@?[A-Za-z][A-Za-z0-9_]{2,31}$")


def _ensure_owner_msg(message: Message, config: Config) -> bool:
    return bool(message.from_user and config.is_owner(message.from_user.id))


def _ensure_owner_cb(callback: CallbackQuery, config: Config) -> bool:
    return bool(callback.from_user and config.is_owner(callback.from_user.id))


async def _edit_or_send(callback: CallbackQuery, text: str, reply_markup=None) -> None:
    try:
        await callback.message.edit_text(text, reply_markup=reply_markup, disable_web_page_preview=True)
    except TelegramBadRequest:
        await callback.message.answer(text, reply_markup=reply_markup, disable_web_page_preview=True)


def _parse_admin_identifier(raw: str) -> tuple[int | None, str | None]:
    text = raw.strip()
    if text.isdigit():
        return int(text), None
    if text.startswith("@") or USERNAME_RE.match(text):
        clean = text.lstrip("@")
        if USERNAME_RE.match(clean):
            return None, clean
    return None, None


async def _resolve_telegram_user(
    bot: Bot,
    user_id: int | None,
    username: str | None,
) -> tuple[int | None, str | None, str | None]:
    """Пытается получить актуальные user_id, username и full_name через getChat."""
    query = user_id if user_id is not None else (f"@{username}" if username else None)
    if query is None:
        return user_id, username, None
    try:
        chat = await bot.get_chat(query)
        resolved_id = chat.id if getattr(chat, "type", None) == "private" else user_id
        resolved_un = chat.username or username
        parts = [p for p in (getattr(chat, "first_name", None), getattr(chat, "last_name", None)) if p]
        full_name = " ".join(parts) if parts else None
        return resolved_id, resolved_un, full_name
    except TelegramAPIError:
        return user_id, username, None


async def _do_add_admin(
    bot: Bot,
    config: Config,
    owner_id: int,
    raw_input: str,
) -> tuple[bool, str]:
    user_id, username = _parse_admin_identifier(raw_input)
    if user_id is None and username is None:
        return False, TEXTS["err_invalid_admin_input"]

    if user_id is not None and config.is_owner(user_id):
        return False, TEXTS["err_cannot_add_owner"]

    user_id, username, full_name = await _resolve_telegram_user(bot, user_id, username)
    if user_id is not None and config.is_owner(user_id):
        return False, TEXTS["err_cannot_add_owner"]

    created, record = await db.add_admin(
        config.db_path,
        user_id=user_id,
        username=username,
        full_name=full_name,
        added_by=owner_id,
        days=config.default_admin_days,
    )
    label = fmt_admin_label(record.get("user_id"), record.get("username"))
    exp_str = fmt_dt(record.get("expires_at"), config.tz)

    if not created:
        return True, TEXTS["admin_already_active"].format(label=label, expires_at=exp_str)

    await safe_notify_user(
        bot,
        record.get("user_id"),
        TEXTS["admin_added_notify"].format(
            expires_at=exp_str,
            spamblock_bot=esc(config.spamblock_bot_username),
        ),
    )
    return True, TEXTS["admin_added_ok"].format(
        label=label,
        days=config.default_admin_days,
        expires_at=exp_str,
    )


async def _build_admins_list_view(config: Config) -> tuple[str, object]:
    admins = await db.list_admins(config.db_path, only_active=False)
    if not admins:
        return TEXTS["admins_list_empty"], admins_list_kb(has_inactive=False)

    lines: list[str] = []
    has_inactive = False
    for a in admins:
        label = fmt_admin_label(a.get("user_id"), a.get("username"))
        if a.get("_effective_active"):
            exp_str = fmt_dt(a.get("expires_at"), config.tz, with_time=True)
            lines.append(f"🟢 {label} — активен до <b>{exp_str}</b>")
        else:
            has_inactive = True
            if a.get("revoke_reason") == "manual":
                rev_str = fmt_dt(a.get("revoked_at") or a.get("expires_at"), config.tz, with_time=False)
                lines.append(f"🔴 {label} — снят вручную ({rev_str})")
            else:
                exp_str = fmt_dt(a.get("expires_at"), config.tz, with_time=False)
                lines.append(f"🔴 {label} — срок истёк {exp_str}")

    return TEXTS["admins_list_header"].format(rows="\n".join(lines)), admins_list_kb(has_inactive=has_inactive)


# ---------------------------------------------------------------------------
# Добавление админа (кнопка + команда /add_admin)
# ---------------------------------------------------------------------------

@router.callback_query(F.data == "own:add_admin")
async def cb_add_admin(callback: CallbackQuery, state: FSMContext, config: Config) -> None:
    if not _ensure_owner_cb(callback, config):
        await callback.answer(TEXTS["owner_only"], show_alert=True)
        return
    await state.set_state(OwnerStates.adding_admin)
    await _edit_or_send(callback, TEXTS["ask_add_admin"], reply_markup=cancel_kb("menu:main"))
    await callback.answer()


@router.message(OwnerStates.adding_admin)
async def msg_add_admin(message: Message, state: FSMContext, config: Config) -> None:
    if not _ensure_owner_msg(message, config):
        await state.clear()
        return

    raw = (message.text or "").strip()
    ok, reply = await _do_add_admin(message.bot, config, message.from_user.id, raw)
    if not ok:
        await message.answer(reply, reply_markup=cancel_kb("menu:main"))
        return

    await state.clear()
    await message.answer(reply, reply_markup=owner_main_menu_kb())


@router.message(Command("add_admin"))
async def cmd_add_admin(message: Message, command: CommandObject, state: FSMContext, config: Config) -> None:
    if not _ensure_owner_msg(message, config):
        await message.answer(TEXTS["owner_only"])
        return

    arg = (command.args or "").strip()
    if not arg:
        await state.set_state(OwnerStates.adding_admin)
        await message.answer(TEXTS["ask_add_admin"], reply_markup=cancel_kb("menu:main"))
        return

    _, reply = await _do_add_admin(message.bot, config, message.from_user.id, arg)
    await message.answer(reply, reply_markup=owner_main_menu_kb())


# ---------------------------------------------------------------------------
# Список администрации (кнопка + команда /admins)
# ---------------------------------------------------------------------------

@router.callback_query(F.data == "own:list_admins")
async def cb_list_admins(callback: CallbackQuery, state: FSMContext, config: Config) -> None:
    if not _ensure_owner_cb(callback, config):
        await callback.answer(TEXTS["owner_only"], show_alert=True)
        return
    await state.clear()
    text, kb = await _build_admins_list_view(config)
    await _edit_or_send(callback, text, reply_markup=kb)
    await callback.answer()


@router.message(Command("admins"))
async def cmd_admins(message: Message, config: Config) -> None:
    if not _ensure_owner_msg(message, config):
        await message.answer(TEXTS["owner_only"])
        return
    text, kb = await _build_admins_list_view(config)
    await message.answer(text, reply_markup=kb)


@router.callback_query(F.data == "own:del_history_pick")
async def cb_del_history_pick(callback: CallbackQuery, config: Config) -> None:
    if not _ensure_owner_cb(callback, config):
        await callback.answer(TEXTS["owner_only"], show_alert=True)
        return
    admins = await db.list_admins(config.db_path, only_active=False)
    inactive = [a for a in admins if not a.get("_effective_active")]
    if not inactive:
        await callback.answer("Нет истёкших записей для удаления.", show_alert=True)
        return
    await _edit_or_send(
        callback,
        "🗑 Выберите неактивную запись для удаления из истории:",
        reply_markup=pick_admin_for_delete_history_kb(admins),
    )
    await callback.answer()


@router.callback_query(F.data.startswith("own:del_hist:"))
async def cb_del_history_confirm(callback: CallbackQuery, config: Config) -> None:
    if not _ensure_owner_cb(callback, config):
        await callback.answer(TEXTS["owner_only"], show_alert=True)
        return
    record_id = int(callback.data.split(":")[2])
    deleted = await db.delete_admin_record(config.db_path, record_id, callback.from_user.id)
    if deleted:
        label = fmt_admin_label(deleted.get("user_id"), deleted.get("username"))
        await callback.answer("Запись удалена.")
        text, kb = await _build_admins_list_view(config)
        await _edit_or_send(
            callback,
            f"{TEXTS['delete_history_ok'].format(label=label)}\n\n{text}",
            reply_markup=kb,
        )
    else:
        await callback.answer("Запись не найдена.", show_alert=True)


# ---------------------------------------------------------------------------
# Продление админки
# ---------------------------------------------------------------------------

@router.callback_query(F.data == "own:extend_admin")
async def cb_extend_admin(callback: CallbackQuery, state: FSMContext, config: Config) -> None:
    if not _ensure_owner_cb(callback, config):
        await callback.answer(TEXTS["owner_only"], show_alert=True)
        return
    await state.clear()
    admins = await db.list_admins(config.db_path, only_active=False)
    if not admins:
        await _edit_or_send(callback, TEXTS["admins_list_empty"], reply_markup=admins_list_kb(False))
        await callback.answer()
        return

    await _edit_or_send(
        callback,
        TEXTS["extend_choose_admin"],
        reply_markup=pick_admin_for_extend_kb(admins, config.tz),
    )
    await callback.answer()


@router.callback_query(F.data.startswith("own:ext_pick:"))
async def cb_extend_pick(callback: CallbackQuery, state: FSMContext, config: Config) -> None:
    if not _ensure_owner_cb(callback, config):
        await callback.answer(TEXTS["owner_only"], show_alert=True)
        return
    record_id = int(callback.data.split(":")[2])
    record = await db.get_admin_by_record_id(config.db_path, record_id)
    if not record:
        await callback.answer("Админ не найден.", show_alert=True)
        return

    await state.set_state(OwnerStates.extending_admin_days)
    await state.update_data(extend_record_id=record_id)

    label = fmt_admin_label(record.get("user_id"), record.get("username"))
    exp_str = fmt_dt(record.get("expires_at"), config.tz)
    status_text = f"активен до {exp_str}" if record["is_active"] == 1 else f"истёк {exp_str}"
    await _edit_or_send(
        callback,
        TEXTS["extend_ask_days"].format(
            label=label,
            status_text=status_text,
            max_days=config.max_extend_days,
        ),
        reply_markup=cancel_kb("own:extend_admin"),
    )
    await callback.answer()


@router.message(OwnerStates.extending_admin_days)
async def msg_extend_days(message: Message, state: FSMContext, config: Config) -> None:
    if not _ensure_owner_msg(message, config):
        await state.clear()
        return

    raw = (message.text or "").strip()
    if not raw.isdigit():
        await message.answer(
            TEXTS["err_extend_days"].format(max_days=config.max_extend_days),
            reply_markup=cancel_kb("own:extend_admin"),
        )
        return

    days = int(raw)
    if days < 1 or days > config.max_extend_days:
        await message.answer(
            TEXTS["err_extend_days"].format(max_days=config.max_extend_days),
            reply_markup=cancel_kb("own:extend_admin"),
        )
        return

    data = await state.get_data()
    record_id = data.get("extend_record_id")
    updated = await db.extend_admin(config.db_path, int(record_id), days, message.from_user.id)
    await state.clear()

    if not updated:
        await message.answer("⚠️ Запись администратора не найдена.", reply_markup=owner_main_menu_kb())
        return

    label = fmt_admin_label(updated.get("user_id"), updated.get("username"))
    exp_str = fmt_dt(updated.get("expires_at"), config.tz)
    await safe_notify_user(
        message.bot,
        updated.get("user_id"),
        TEXTS["admin_extended_notify"].format(days=days, expires_at=exp_str),
    )
    await message.answer(
        TEXTS["extend_ok"].format(label=label, days=days, expires_at=exp_str),
        reply_markup=owner_main_menu_kb(),
    )


# ---------------------------------------------------------------------------
# Снятие админки (кнопка + команда /remove_admin)
# ---------------------------------------------------------------------------

@router.callback_query(F.data == "own:revoke_admin")
async def cb_revoke_admin(callback: CallbackQuery, state: FSMContext, config: Config) -> None:
    if not _ensure_owner_cb(callback, config):
        await callback.answer(TEXTS["owner_only"], show_alert=True)
        return
    await state.clear()
    active = await db.list_admins(config.db_path, only_active=True)
    if not active:
        await _edit_or_send(callback, TEXTS["revoke_no_active"], reply_markup=owner_main_menu_kb())
        await callback.answer()
        return

    await _edit_or_send(
        callback,
        TEXTS["revoke_choose_admin"],
        reply_markup=pick_admin_for_revoke_kb(active, config.tz),
    )
    await callback.answer()


@router.callback_query(F.data.startswith("own:rev_pick:"))
async def cb_revoke_pick(callback: CallbackQuery, config: Config) -> None:
    if not _ensure_owner_cb(callback, config):
        await callback.answer(TEXTS["owner_only"], show_alert=True)
        return
    record_id = int(callback.data.split(":")[2])
    record = await db.get_admin_by_record_id(config.db_path, record_id)
    if not record:
        await callback.answer("Админ не найден.", show_alert=True)
        return

    label = fmt_admin_label(record.get("user_id"), record.get("username"))
    await _edit_or_send(
        callback,
        TEXTS["revoke_confirm"].format(label=label),
        reply_markup=revoke_confirm_kb(record_id),
    )
    await callback.answer()


@router.callback_query(F.data.startswith("own:rev_yes:"))
async def cb_revoke_confirm(callback: CallbackQuery, config: Config) -> None:
    if not _ensure_owner_cb(callback, config):
        await callback.answer(TEXTS["owner_only"], show_alert=True)
        return
    record_id = int(callback.data.split(":")[2])
    updated = await db.revoke_admin(
        config.db_path,
        record_id,
        reason="manual",
        actor_id=callback.from_user.id,
    )
    if not updated:
        await callback.answer("Админ не найден.", show_alert=True)
        return

    label = fmt_admin_label(updated.get("user_id"), updated.get("username"))
    await safe_notify_user(
        callback.bot,
        updated.get("user_id"),
        TEXTS["admin_revoked_notify"].format(contact=esc(config.access_contact)),
    )
    await _edit_or_send(
        callback,
        TEXTS["revoke_ok"].format(label=label),
        reply_markup=owner_main_menu_kb(),
    )
    await callback.answer()


@router.message(Command("remove_admin"))
async def cmd_remove_admin(message: Message, command: CommandObject, config: Config) -> None:
    if not _ensure_owner_msg(message, config):
        await message.answer(TEXTS["owner_only"])
        return
    arg = (command.args or "").strip()
    if not arg:
        active = await db.list_admins(config.db_path, only_active=True)
        if not active:
            await message.answer(TEXTS["revoke_no_active"], reply_markup=owner_main_menu_kb())
            return
        await message.answer(
            TEXTS["revoke_choose_admin"],
            reply_markup=pick_admin_for_revoke_kb(active, config.tz),
        )
        return

    user_id, username = _parse_admin_identifier(arg)
    if user_id is None and username is None:
        await message.answer(TEXTS["err_invalid_admin_input"])
        return

    record = await db.find_admin_record(config.db_path, user_id=user_id, username=username)
    if not record:
        await message.answer("⚠️ Администратор с такими данными не найден.")
        return

    updated = await db.revoke_admin(
        config.db_path,
        record["id"],
        reason="manual",
        actor_id=message.from_user.id,
    )
    label = fmt_admin_label(updated.get("user_id"), updated.get("username"))
    await safe_notify_user(
        message.bot,
        updated.get("user_id"),
        TEXTS["admin_revoked_notify"].format(contact=esc(config.access_contact)),
    )
    await message.answer(TEXTS["revoke_ok"].format(label=label), reply_markup=owner_main_menu_kb())


# ---------------------------------------------------------------------------
# Управление каналом, шаблоном и подписью
# ---------------------------------------------------------------------------

async def _build_channel_panel(bot: Bot, config: Config) -> str:
    ch_id = await get_channel_id(config)
    ch_info, perms_info, _ = await inspect_channel(bot, ch_id)
    footer = await db.get_setting(config.db_path, "post_footer", "")
    footer_info = f"<code>{esc(footer)}</code>" if footer.strip() else "<i>нет</i>"
    interval = await db.get_post_interval_minutes(config.db_path, config.post_interval_minutes)
    auto_close = await db.get_auto_close_minutes(config.db_path, config.auto_close_minutes)
    return TEXTS["channel_panel"].format(
        channel_info=ch_info,
        perms_info=perms_info,
        footer_info=footer_info,
        interval=interval,
        auto_close=auto_close,
    )


@router.callback_query(F.data == "own:channel")
async def cb_channel_panel(callback: CallbackQuery, state: FSMContext, config: Config) -> None:
    if not _ensure_owner_cb(callback, config):
        await callback.answer(TEXTS["owner_only"], show_alert=True)
        return
    await state.clear()
    text = await _build_channel_panel(callback.bot, config)
    await _edit_or_send(callback, text, reply_markup=channel_manage_kb())
    await callback.answer()


@router.callback_query(F.data == "own:set_channel")
async def cb_set_channel(callback: CallbackQuery, state: FSMContext, config: Config) -> None:
    if not _ensure_owner_cb(callback, config):
        await callback.answer(TEXTS["owner_only"], show_alert=True)
        return
    await state.set_state(OwnerStates.setting_channel)
    await _edit_or_send(callback, TEXTS["ask_set_channel"], reply_markup=cancel_kb("own:channel"))
    await callback.answer()


async def _apply_channel_setting(bot: Bot, config: Config, owner_id: int, raw_target: str) -> tuple[bool, str]:
    target = raw_target.strip()
    if not target:
        return False, TEXTS["err_channel_invalid"].format(raw="")
    try:
        chat = await bot.get_chat(target)
    except TelegramAPIError:
        return False, TEXTS["err_channel_invalid"].format(raw=esc(target))

    stored_id = str(chat.id)
    await db.set_setting(config.db_path, "channel_id", stored_id)
    await db.add_log(
        config.db_path,
        owner_id,
        "channel_updated",
        {"channel_id": stored_id, "title": chat.title, "username": chat.username},
    )
    ch_info, perms_info, _ = await inspect_channel(bot, stored_id)
    return True, TEXTS["channel_set_ok"].format(channel_info=ch_info, perms_info=perms_info)


@router.message(OwnerStates.setting_channel)
async def msg_set_channel(message: Message, state: FSMContext, config: Config) -> None:
    if not _ensure_owner_msg(message, config):
        await state.clear()
        return

    raw_target = ""
    if message.forward_from_chat:
        raw_target = str(message.forward_from_chat.id)
    elif message.text:
        raw_target = message.text.strip()

    ok, reply = await _apply_channel_setting(message.bot, config, message.from_user.id, raw_target)
    if not ok:
        await message.answer(reply, reply_markup=cancel_kb("own:channel"))
        return

    await state.clear()
    await message.answer(reply, reply_markup=channel_manage_kb())


@router.message(Command("set_channel"))
async def cmd_set_channel(message: Message, command: CommandObject, state: FSMContext, config: Config) -> None:
    if not _ensure_owner_msg(message, config):
        await message.answer(TEXTS["owner_only"])
        return
    arg = (command.args or "").strip()
    if not arg:
        await state.set_state(OwnerStates.setting_channel)
        await message.answer(TEXTS["ask_set_channel"], reply_markup=cancel_kb("own:channel"))
        return
    _, reply = await _apply_channel_setting(message.bot, config, message.from_user.id, arg)
    await message.answer(reply, reply_markup=channel_manage_kb())


@router.callback_query(F.data == "own:edit_tpl")
async def cb_edit_template(callback: CallbackQuery, state: FSMContext, config: Config) -> None:
    if not _ensure_owner_cb(callback, config):
        await callback.answer(TEXTS["owner_only"], show_alert=True)
        return
    await state.set_state(OwnerStates.editing_template)
    current = await db.get_setting(config.db_path, "post_template", DEFAULT_POST_TEMPLATE)
    await _edit_or_send(
        callback,
        f"{TEXTS['ask_edit_template']}\n\n<b>Текущий шаблон:</b>\n<pre>{esc(current)}</pre>",
        reply_markup=cancel_kb("own:channel"),
    )
    await callback.answer()


@router.message(OwnerStates.editing_template)
async def msg_edit_template(message: Message, state: FSMContext, config: Config) -> None:
    if not _ensure_owner_msg(message, config):
        await state.clear()
        return
    new_tpl = (message.text or "").strip()
    if not new_tpl or len(new_tpl) > 2500:
        await message.answer("⚠️ Шаблон не может быть пустым или длиннее 2500 символов.", reply_markup=cancel_kb("own:channel"))
        return
    await db.set_setting(config.db_path, "post_template", new_tpl)
    await db.add_log(config.db_path, message.from_user.id, "template_updated", {"length": len(new_tpl)})
    await state.clear()
    await message.answer(TEXTS["template_saved"], reply_markup=channel_manage_kb())


@router.callback_query(F.data == "own:reset_tpl")
async def cb_reset_template(callback: CallbackQuery, config: Config) -> None:
    if not _ensure_owner_cb(callback, config):
        await callback.answer(TEXTS["owner_only"], show_alert=True)
        return
    await db.set_setting(config.db_path, "post_template", DEFAULT_POST_TEMPLATE)
    await db.add_log(config.db_path, callback.from_user.id, "template_reset")
    await callback.answer("Шаблон сброшен.")
    text = await _build_channel_panel(callback.bot, config)
    await _edit_or_send(callback, f"{TEXTS['template_reset']}\n\n{text}", reply_markup=channel_manage_kb())


@router.callback_query(F.data == "own:edit_footer")
async def cb_edit_footer(callback: CallbackQuery, state: FSMContext, config: Config) -> None:
    if not _ensure_owner_cb(callback, config):
        await callback.answer(TEXTS["owner_only"], show_alert=True)
        return
    await state.set_state(OwnerStates.editing_footer)
    cur = await db.get_setting(config.db_path, "post_footer", "")
    cur_display = f"<code>{esc(cur)}</code>" if cur.strip() else "<i>нет</i>"
    await _edit_or_send(
        callback,
        TEXTS["ask_edit_footer"].format(current=cur_display),
        reply_markup=cancel_kb("own:channel"),
    )
    await callback.answer()


@router.message(OwnerStates.editing_footer)
async def msg_edit_footer(message: Message, state: FSMContext, config: Config) -> None:
    if not _ensure_owner_msg(message, config):
        await state.clear()
        return
    raw = (message.text or "").strip()
    new_footer = "" if raw == "-" else raw
    if len(new_footer) > 400:
        await message.answer("⚠️ Подпись должна быть не длиннее 400 символов.", reply_markup=cancel_kb("own:channel"))
        return
    await db.set_setting(config.db_path, "post_footer", new_footer)
    await db.add_log(config.db_path, message.from_user.id, "footer_updated", {"footer": new_footer})
    await state.clear()
    await message.answer(TEXTS["footer_saved"], reply_markup=channel_manage_kb())


# ---------------------------------------------------------------------------
# Настройка интервала между постами и времени автозакрытия
# ---------------------------------------------------------------------------

async def _save_post_interval(config: Config, owner_id: int, minutes: int) -> None:
    await db.set_setting(config.db_path, "post_interval_minutes", str(minutes))
    await db.add_log(config.db_path, owner_id, "interval_updated", {"minutes": minutes})


async def _save_auto_close(config: Config, owner_id: int, minutes: int) -> None:
    await db.set_setting(config.db_path, "auto_close_minutes", str(minutes))
    await db.add_log(config.db_path, owner_id, "auto_close_updated", {"minutes": minutes})


@router.callback_query(F.data == "own:edit_interval")
async def cb_edit_interval(callback: CallbackQuery, state: FSMContext, config: Config) -> None:
    if not _ensure_owner_cb(callback, config):
        await callback.answer(TEXTS["owner_only"], show_alert=True)
        return
    await state.set_state(OwnerStates.editing_post_interval)
    cur = await db.get_post_interval_minutes(config.db_path, config.post_interval_minutes)
    await _edit_or_send(
        callback,
        TEXTS["ask_edit_interval"].format(current=cur),
        reply_markup=interval_presets_kb(),
    )
    await callback.answer()


@router.callback_query(F.data.startswith("own:set_interval:"))
async def cb_set_interval_preset(callback: CallbackQuery, state: FSMContext, config: Config) -> None:
    if not _ensure_owner_cb(callback, config):
        await callback.answer(TEXTS["owner_only"], show_alert=True)
        return
    minutes = int(callback.data.split(":")[2])
    await _save_post_interval(config, callback.from_user.id, minutes)
    await state.clear()
    panel = await _build_channel_panel(callback.bot, config)
    await _edit_or_send(
        callback,
        f"{TEXTS['interval_saved'].format(minutes=minutes)}\n\n{panel}",
        reply_markup=channel_manage_kb(),
    )
    await callback.answer(f"Интервал: {minutes} мин")


@router.message(OwnerStates.editing_post_interval)
async def msg_edit_interval(message: Message, state: FSMContext, config: Config) -> None:
    if not _ensure_owner_msg(message, config):
        await state.clear()
        return
    raw = (message.text or "").strip()
    if not raw.isdigit() or not (0 <= int(raw) <= 1440):
        await message.answer(TEXTS["err_edit_interval"], reply_markup=interval_presets_kb())
        return
    minutes = int(raw)
    await _save_post_interval(config, message.from_user.id, minutes)
    await state.clear()
    panel = await _build_channel_panel(message.bot, config)
    await message.answer(
        f"{TEXTS['interval_saved'].format(minutes=minutes)}\n\n{panel}",
        reply_markup=channel_manage_kb(),
    )


@router.callback_query(F.data == "own:edit_autoclose")
async def cb_edit_autoclose(callback: CallbackQuery, state: FSMContext, config: Config) -> None:
    if not _ensure_owner_cb(callback, config):
        await callback.answer(TEXTS["owner_only"], show_alert=True)
        return
    await state.set_state(OwnerStates.editing_auto_close)
    cur = await db.get_auto_close_minutes(config.db_path, config.auto_close_minutes)
    await _edit_or_send(
        callback,
        TEXTS["ask_edit_auto_close"].format(current=cur),
        reply_markup=autoclose_presets_kb(),
    )
    await callback.answer()


@router.callback_query(F.data.startswith("own:set_autoclose:"))
async def cb_set_autoclose_preset(callback: CallbackQuery, state: FSMContext, config: Config) -> None:
    if not _ensure_owner_cb(callback, config):
        await callback.answer(TEXTS["owner_only"], show_alert=True)
        return
    minutes = int(callback.data.split(":")[2])
    await _save_auto_close(config, callback.from_user.id, minutes)
    await state.clear()
    panel = await _build_channel_panel(callback.bot, config)
    await _edit_or_send(
        callback,
        f"{TEXTS['auto_close_saved'].format(minutes=minutes)}\n\n{panel}",
        reply_markup=channel_manage_kb(),
    )
    await callback.answer(f"Автозакрытие: {minutes} мин")


@router.message(OwnerStates.editing_auto_close)
async def msg_edit_autoclose(message: Message, state: FSMContext, config: Config) -> None:
    if not _ensure_owner_msg(message, config):
        await state.clear()
        return
    raw = (message.text or "").strip()
    if not raw.isdigit() or not (1 <= int(raw) <= 10080):
        await message.answer(TEXTS["err_edit_auto_close"], reply_markup=autoclose_presets_kb())
        return
    minutes = int(raw)
    await _save_auto_close(config, message.from_user.id, minutes)
    await state.clear()
    panel = await _build_channel_panel(message.bot, config)
    await message.answer(
        f"{TEXTS['auto_close_saved'].format(minutes=minutes)}\n\n{panel}",
        reply_markup=channel_manage_kb(),
    )


# ---------------------------------------------------------------------------
# Управление платформами (кнопка + команда /platforms)
# ---------------------------------------------------------------------------

@router.callback_query(F.data == "own:platforms")
async def cb_platforms(callback: CallbackQuery, state: FSMContext, config: Config) -> None:
    if not _ensure_owner_cb(callback, config):
        await callback.answer(TEXTS["owner_only"], show_alert=True)
        return
    await state.clear()
    platforms = await db.get_active_platforms(config.db_path)
    await _edit_or_send(callback, TEXTS["platforms_panel"], reply_markup=platforms_manage_kb(platforms))
    await callback.answer()


@router.message(Command("platforms"))
async def cmd_platforms(message: Message, config: Config) -> None:
    if not _ensure_owner_msg(message, config):
        await message.answer(TEXTS["owner_only"])
        return
    platforms = await db.get_active_platforms(config.db_path)
    await message.answer(TEXTS["platforms_panel"], reply_markup=platforms_manage_kb(platforms))


@router.callback_query(F.data == "own:plat_add")
async def cb_platform_add(callback: CallbackQuery, state: FSMContext, config: Config) -> None:
    if not _ensure_owner_cb(callback, config):
        await callback.answer(TEXTS["owner_only"], show_alert=True)
        return
    await state.set_state(OwnerStates.adding_platform)
    await _edit_or_send(callback, TEXTS["ask_add_platform"], reply_markup=cancel_kb("own:platforms"))
    await callback.answer()


@router.message(OwnerStates.adding_platform)
async def msg_platform_add(message: Message, state: FSMContext, config: Config) -> None:
    if not _ensure_owner_msg(message, config):
        await state.clear()
        return
    name = (message.text or "").strip()
    if len(name) < 2 or len(name) > 60:
        await message.answer(TEXTS["err_platform_name"], reply_markup=cancel_kb("own:platforms"))
        return

    added, clean_name = await db.add_platform(config.db_path, name, message.from_user.id)
    await state.clear()
    platforms = await db.get_active_platforms(config.db_path)
    prefix = (
        TEXTS["platform_added_ok"].format(name=esc(clean_name))
        if added
        else f"ℹ️ Платформа <b>{esc(clean_name)}</b> уже есть в списке."
    )
    await message.answer(f"{prefix}\n\n{TEXTS['platforms_panel']}", reply_markup=platforms_manage_kb(platforms))


@router.callback_query(F.data.startswith("own:plat_del:"))
async def cb_platform_del(callback: CallbackQuery, config: Config) -> None:
    if not _ensure_owner_cb(callback, config):
        await callback.answer(TEXTS["owner_only"], show_alert=True)
        return
    plat_id = int(callback.data.split(":")[2])
    removed = await db.remove_platform(config.db_path, plat_id, callback.from_user.id)
    platforms = await db.get_active_platforms(config.db_path)
    if removed:
        await callback.answer(f"Удалено: {removed}")
        await _edit_or_send(
            callback,
            f"{TEXTS['platform_deleted_ok'].format(name=esc(removed))}\n\n{TEXTS['platforms_panel']}",
            reply_markup=platforms_manage_kb(platforms),
        )
    else:
        await callback.answer("Платформа не найдена.", show_alert=True)


# ---------------------------------------------------------------------------
# Логи публикаций и статистика (день / неделя / последние посты / админка)
# ---------------------------------------------------------------------------

async def _build_logs_view(config: Config, tab: str) -> str:
    if tab == "stats":
        stats = await db.get_publication_stats(config.db_path, config.tz, days=7)
        lines: list[str] = [f"📊 <b>Статистика публикаций</b> (часовой пояс: <code>{esc(config.timezone_name)}</code>)\n"]

        lines.append(f"📅 <b>Сегодня ({stats['today_date']}): всего {stats['today_total']}</b>")
        if stats["today_by_author"]:
            for label, cnt in stats["today_by_author"]:
                lines.append(f"  • {esc(label)} — <b>{cnt}</b>")
        else:
            lines.append("  • <i>публикаций пока нет</i>")

        lines.append(f"\n🗓 <b>Итого за 7 дней: всего {stats['week_total']}</b>")
        if stats["week_by_author"]:
            for label, cnt in stats["week_by_author"]:
                lines.append(f"  • {esc(label)} — <b>{cnt}</b>")
        else:
            lines.append("  • <i>публикаций за неделю не было</i>")

        lines.append("\n📆 <b>По дням (последние 7 дней):</b>")
        for day in stats["daily"]:
            if day["total"] == 0:
                lines.append(f"  <b>{day['date']}</b>: 0")
            else:
                breakdown = ", ".join(f"{esc(lbl)}: <b>{cnt}</b>" for lbl, cnt in day["by_author"])
                lines.append(f"  <b>{day['date']}</b> ({day['total']}): {breakdown}")
        return "\n".join(lines)

    if tab == "pubs":
        pubs = await db.get_recent_publications(config.db_path, limit=15)
        if not pubs:
            return "📰 <b>Последние публикации</b>\n\n<i>Публикаций пока нет.</i>"
        lines = ["📰 <b>Последние 15 публикаций</b>\n"]
        status_map = {"published": "🟢 открыт", "closed": "🔒 закрыт", "deleted": "🗑 удалён"}
        for p in pubs:
            author = f"@{esc(p['author_username'])}" if p.get("author_username") else f"ID:{p['author_id']}"
            when = fmt_dt(p.get("published_at"), config.tz)
            st = status_map.get(p["status"], p["status"])
            link = f' · <a href="{esc(p["post_url"])}">пост</a>' if p.get("post_url") else ""
            lines.append(
                f"• <b>#{p['id']}</b> [{when}] {author} — {esc(p['platform'])} ({esc(p['payment'])}) — {st}{link}"
            )
        return "\n".join(lines)

    # tab == "admin"
    admin_actions = (
        "admin_added",
        "admin_extended",
        "admin_expired",
        "admin_revoked_by_owner",
        "admin_deleted_from_history",
        "channel_updated",
        "interval_updated",
        "auto_close_updated",
        "platform_added",
        "platform_removed",
    )
    rows = await db.get_recent_logs(config.db_path, limit=20, actions=admin_actions)
    if not rows:
        return "🛡 <b>Логи администрации</b>\n\n<i>Событий пока нет.</i>"

    action_titles = {
        "admin_added": "➕ Добавлен админ",
        "admin_extended": "⏳ Продлена админка",
        "admin_expired": "⏰ Автоснятие (истёк срок)",
        "admin_revoked_by_owner": "🚫 Снят владельцем",
        "admin_deleted_from_history": "🗑 Удалён из истории",
        "channel_updated": "📢 Обновлён канал",
        "interval_updated": "⏱ Изменён интервал постов",
        "auto_close_updated": "🔒 Изменено автозакрытие",
        "platform_added": "🗂 Добавлена платформа",
        "platform_removed": "🗂 Удалена платформа",
    }
    lines = ["🛡 <b>Последние 20 событий администрации</b>\n"]
    for r in rows:
        when = fmt_dt(r.get("created_at"), config.tz)
        title = action_titles.get(r["action"], r["action"])
        p = r.get("payload_obj") or {}
        target = p.get("target_username") or p.get("username")
        tid = p.get("target_user_id") or p.get("user_id")
        details = ""
        if target or tid:
            details = f" ({fmt_admin_label(tid, target)})"
        elif p.get("name"):
            details = f" ({esc(p['name'])})"
        elif p.get("channel_id"):
            details = f" (<code>{esc(p['channel_id'])}</code>)"
        elif p.get("minutes") is not None:
            details = f" ({p['minutes']} мин)"
        if p.get("days"):
            details += f" +{p['days']} дн."
        lines.append(f"• [{when}] {title}{details}")
    return "\n".join(lines)


@router.callback_query(F.data.startswith("own:logs:"))
async def cb_logs(callback: CallbackQuery, state: FSMContext, config: Config) -> None:
    if not _ensure_owner_cb(callback, config):
        await callback.answer(TEXTS["owner_only"], show_alert=True)
        return
    await state.clear()
    tab = callback.data.split(":")[2]
    if tab not in ("stats", "pubs", "admin"):
        tab = "stats"
    text = await _build_logs_view(config, tab)
    await _edit_or_send(callback, text, reply_markup=logs_tabs_kb(tab))
    await callback.answer()


@router.message(Command("logs"))
async def cmd_logs(message: Message, config: Config) -> None:
    if not _ensure_owner_msg(message, config):
        await message.answer(TEXTS["owner_only"])
        return
    text = await _build_logs_view(config, "stats")
    await message.answer(text, reply_markup=logs_tabs_kb("stats"), disable_web_page_preview=True)
