import logging
from datetime import datetime, timedelta, tzinfo
from typing import Any

from aiogram import F, Router
from aiogram.exceptions import TelegramBadRequest
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message

import database as db
from config import Config
from handlers.common import render_main_menu
from keyboards import (
    cancel_kb,
    draft_edit_fields_kb,
    edit_existing_task_fields_kb,
    my_tasks_list_kb,
    platforms_choose_kb,
    schedule_presets_kb,
    task_manage_kb,
    task_preview_kb,
)
from services import (
    TaskRateLimiter,
    access_denied_text,
    check_user_access,
    close_task_in_channel,
    delete_task_from_channel,
    publish_task_to_channel,
    render_post_for_task,
    update_published_task_in_channel,
)
from states import TaskCreationStates, TaskEditStates
from texts import (
    DEFAULT_POST_TEMPLATE,
    TEXTS,
    esc,
    fmt_dt,
    fmt_duration,
    fmt_time,
    render_task_post,
    to_iso,
    utc_now,
)

logger = logging.getLogger("tasks_bot.tasks")
router = Router(name="tasks")


async def _edit_or_send(callback: CallbackQuery, text: str, reply_markup=None) -> None:
    try:
        await callback.message.edit_text(text, reply_markup=reply_markup, disable_web_page_preview=True)
    except TelegramBadRequest:
        await callback.message.answer(text, reply_markup=reply_markup, disable_web_page_preview=True)


def parse_payment_digits(raw: str) -> str | None:
    """Принимает только положительные цифры и автоматически добавляет символ ₽."""
    text = raw.strip()
    if not text.isdigit():
        return None
    amount = int(text)
    if amount <= 0 or amount > 10_000_000:
        return None
    return f"{amount} ₽"


async def _render_draft_preview_text(config: Config, data: dict[str, Any]) -> str:
    template = await db.get_setting(config.db_path, "post_template", DEFAULT_POST_TEMPLATE)
    footer = await db.get_setting(config.db_path, "post_footer", "")
    qty_str = str(data["quantity"])
    post_body = render_task_post(
        template=template,
        platform=data["platform"],
        payment=data["payment"],
        quantity=qty_str,
        description=data["description"],
        footer=footer,
    )
    return TEXTS["preview_header"].format(
        quantity=esc(qty_str),
        post_body=post_body,
    )


async def _show_preview(target: Message | CallbackQuery, state: FSMContext, config: Config) -> None:
    await state.set_state(TaskCreationStates.preview)
    await state.update_data(editing_single_field=False)
    data = await state.get_data()
    text = await _render_draft_preview_text(config, data)
    if isinstance(target, CallbackQuery):
        await _edit_or_send(target, text, reply_markup=task_preview_kb())
    else:
        await target.answer(text, reply_markup=task_preview_kb(), disable_web_page_preview=True)


def parse_schedule_input(raw: str, tz: tzinfo) -> datetime | None:
    """
    Парсит время отложенной публикации строго в формате 'ЧЧ:ММ'
    (сегодня в tz, либо завтра если время сегодня уже прошло).
    Возвращает UTC datetime или None.
    """
    text = raw.strip()
    now_local = utc_now().astimezone(tz)
    try:
        t = datetime.strptime(text, "%H:%M")
        local_dt = now_local.replace(hour=t.hour, minute=t.minute, second=0, microsecond=0)
        if local_dt <= now_local:
            local_dt += timedelta(days=1)
        return local_dt.astimezone(utc_now().tzinfo)
    except ValueError:
        return None


def _can_manage_task(config: Config, user_id: int, task: dict[str, Any]) -> bool:
    return config.is_owner(user_id) or int(task["author_id"]) == user_id


def _format_task_card(task: dict[str, Any], config: Config) -> str:
    status_labels = {
        "published": "🟢 Опубликовано (активно)",
        "scheduled": "🕒 Запланировано",
        "closed": "🔒 Закрыто",
        "deleted": "🗑 Удалено",
        "cancelled": "❌ Отменено",
    }
    st = status_labels.get(task["status"], task["status"])
    lines = [
        f"📌 <b>Задание #{task['id']}</b>",
        f"Статус: {st}",
        f"▸ <b>Платформа:</b> {esc(task['platform'])}",
        f"▸ <b>Оплата:</b> {esc(task['payment'])}",
        f"▸ <b>Количество:</b> {esc(task['quantity'])}",
        f"▸ <b>Описание:</b> {esc(task['description'][:500])}{'...' if len(task['description']) > 500 else ''}",
    ]
    if task["status"] == "scheduled" and task.get("scheduled_at"):
        lines.append(f"📅 Запланировано на: <b>{fmt_dt(task['scheduled_at'], config.tz)}</b>")
    if task.get("published_at"):
        lines.append(f"📤 Опубликовано: {fmt_dt(task['published_at'], config.tz)}")
    if task["status"] == "published" and task.get("close_at"):
        lines.append(f"⏳ Автозакрытие в: <b>{fmt_dt(task['close_at'], config.tz)}</b>")
    if task.get("closed_at"):
        reason_ru = "автоматически" if task.get("close_reason") == "auto" else "вручную"
        lines.append(f"🔒 Закрыто ({reason_ru}): {fmt_dt(task['closed_at'], config.tz)}")
    if task.get("post_url"):
        lines.append(f'🔗 <a href="{esc(task["post_url"])}">Открыть пост в канале</a>')
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Старт создания задания и отмена
# ---------------------------------------------------------------------------

@router.callback_query(F.data == "task:new")
async def cb_start_task(
    callback: CallbackQuery,
    state: FSMContext,
    config: Config,
    rate_limiter: TaskRateLimiter,
) -> None:
    access = await check_user_access(config, callback.from_user)
    if not access.allowed:
        await callback.answer(access_denied_text(config, access), show_alert=True)
        return

    if not rate_limiter.check_and_record(callback.from_user.id):
        await callback.answer(TEXTS["err_rate_limit"], show_alert=True)
        return

    await state.clear()
    await state.set_state(TaskCreationStates.choosing_platform)
    platforms = await db.get_active_platforms(config.db_path)

    notice = ""
    interval = await db.get_post_interval_minutes(config.db_path, config.post_interval_minutes)
    allowed_now, next_dt = await db.get_next_available_publish_time(
        config.db_path, interval
    )
    if not allowed_now:
        rem = int((next_dt - utc_now()).total_seconds())
        notice = (
            f"ℹ️ <i>Сейчас действует интервал между постами ({interval} мин). "
            f"Ближайшая публикация возможна через {fmt_duration(rem)} (в {fmt_time(next_dt, config.tz)}). "
            f"Вы можете создать черновик и поставить его на отложенную публикацию.</i>\n\n"
        )

    await _edit_or_send(
        callback,
        f"{notice}{TEXTS['step_platform']}",
        reply_markup=platforms_choose_kb(platforms),
    )
    await callback.answer()


@router.callback_query(F.data == "task:cancel")
async def cb_cancel_task(callback: CallbackQuery, state: FSMContext, config: Config) -> None:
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
    await _edit_or_send(callback, f"{TEXTS['draft_cancelled']}\n\n{text}", reply_markup=kb)
    await callback.answer()


# ---------------------------------------------------------------------------
# Шаг 1: Платформа
# ---------------------------------------------------------------------------

@router.callback_query(TaskCreationStates.choosing_platform, F.data.startswith("plat:pick:"))
async def cb_pick_platform(callback: CallbackQuery, state: FSMContext, config: Config) -> None:
    access = await check_user_access(config, callback.from_user)
    if not access.allowed:
        await state.clear()
        await callback.answer(access_denied_text(config, access), show_alert=True)
        return

    plat_id = int(callback.data.split(":")[2])
    platforms = await db.get_active_platforms(config.db_path)
    chosen = next((p["name"] for p in platforms if p["id"] == plat_id), None)
    if not chosen:
        await callback.answer("Платформа не найдена, выберите другую.", show_alert=True)
        return

    data = await state.get_data()
    await state.update_data(platform=chosen)
    if data.get("editing_single_field"):
        await _show_preview(callback, state, config)
    else:
        await state.set_state(TaskCreationStates.entering_payment)
        await _edit_or_send(callback, TEXTS["step_payment"], reply_markup=cancel_kb("task:cancel"))
    await callback.answer()


@router.callback_query(TaskCreationStates.choosing_platform, F.data == "plat:other")
async def cb_pick_platform_other(callback: CallbackQuery, state: FSMContext, config: Config) -> None:
    access = await check_user_access(config, callback.from_user)
    if not access.allowed:
        await state.clear()
        await callback.answer(access_denied_text(config, access), show_alert=True)
        return
    await state.set_state(TaskCreationStates.entering_custom_platform)
    await _edit_or_send(callback, TEXTS["step_custom_platform"], reply_markup=cancel_kb("task:cancel"))
    await callback.answer()


@router.message(TaskCreationStates.entering_custom_platform)
async def msg_custom_platform(message: Message, state: FSMContext, config: Config) -> None:
    access = await check_user_access(config, message.from_user)
    if not access.allowed:
        await state.clear()
        await message.answer(access_denied_text(config, access))
        return

    text = (message.text or "").strip()
    if len(text) < 2 or len(text) > 100:
        await message.answer(TEXTS["err_custom_platform"], reply_markup=cancel_kb("task:cancel"))
        return

    data = await state.get_data()
    await state.update_data(platform=text)
    if data.get("editing_single_field"):
        await _show_preview(message, state, config)
    else:
        await state.set_state(TaskCreationStates.entering_payment)
        await message.answer(TEXTS["step_payment"], reply_markup=cancel_kb("task:cancel"))


# ---------------------------------------------------------------------------
# Шаг 2: Оплата (только цифры -> бот сам добавляет ₽)
# ---------------------------------------------------------------------------

@router.message(TaskCreationStates.entering_payment)
async def msg_payment(message: Message, state: FSMContext, config: Config) -> None:
    access = await check_user_access(config, message.from_user)
    if not access.allowed:
        await state.clear()
        await message.answer(access_denied_text(config, access))
        return

    payment = parse_payment_digits(message.text or "")
    if not payment:
        await message.answer(TEXTS["err_payment"], reply_markup=cancel_kb("task:cancel"))
        return

    data = await state.get_data()
    await state.update_data(payment=payment)
    if data.get("editing_single_field"):
        await _show_preview(message, state, config)
    else:
        await state.set_state(TaskCreationStates.entering_quantity)
        await message.answer(TEXTS["step_quantity"], reply_markup=cancel_kb("task:cancel"))


# ---------------------------------------------------------------------------
# Шаг 3: Количество (можно числом или текстом)
# ---------------------------------------------------------------------------

@router.message(TaskCreationStates.entering_quantity)
async def msg_quantity(message: Message, state: FSMContext, config: Config) -> None:
    access = await check_user_access(config, message.from_user)
    if not access.allowed:
        await state.clear()
        await message.answer(access_denied_text(config, access))
        return

    qty = (message.text or "").strip()
    if not qty or len(qty) > 100:
        await message.answer(TEXTS["err_quantity"], reply_markup=cancel_kb("task:cancel"))
        return

    data = await state.get_data()
    await state.update_data(quantity=qty)
    if data.get("editing_single_field"):
        await _show_preview(message, state, config)
    else:
        await state.set_state(TaskCreationStates.entering_description)
        await message.answer(
            TEXTS["step_description"].format(max_len=config.max_description_len),
            reply_markup=cancel_kb("task:cancel"),
        )


# ---------------------------------------------------------------------------
# Шаг 4: Описание
# ---------------------------------------------------------------------------

@router.message(TaskCreationStates.entering_description)
async def msg_description(message: Message, state: FSMContext, config: Config) -> None:
    access = await check_user_access(config, message.from_user)
    if not access.allowed:
        await state.clear()
        await message.answer(access_denied_text(config, access))
        return

    desc = (message.text or "").strip()
    if not desc:
        await message.answer(TEXTS["err_description_empty"], reply_markup=cancel_kb("task:cancel"))
        return
    if len(desc) > config.max_description_len:
        await message.answer(
            TEXTS["err_description_long"].format(length=len(desc), max_len=config.max_description_len),
            reply_markup=cancel_kb("task:cancel"),
        )
        return

    await state.update_data(description=desc)
    await _show_preview(message, state, config)


# ---------------------------------------------------------------------------
# Шаг 5: Предпросмотр, правка черновика, публикация сейчас и позже
# ---------------------------------------------------------------------------

@router.callback_query(TaskCreationStates.preview, F.data == "draft:edit")
async def cb_draft_edit(callback: CallbackQuery, config: Config) -> None:
    access = await check_user_access(config, callback.from_user)
    if not access.allowed:
        await callback.answer(access_denied_text(config, access), show_alert=True)
        return
    await _edit_or_send(callback, TEXTS["choose_edit_field"], reply_markup=draft_edit_fields_kb())
    await callback.answer()


@router.callback_query(F.data == "draft:back_preview")
async def cb_draft_back_preview(callback: CallbackQuery, state: FSMContext, config: Config) -> None:
    access = await check_user_access(config, callback.from_user)
    if not access.allowed:
        await state.clear()
        await callback.answer(access_denied_text(config, access), show_alert=True)
        return
    data = await state.get_data()
    if not all(k in data for k in ("platform", "payment", "quantity", "description")):
        await callback.answer("Черновик устарел. Создайте задание заново.", show_alert=True)
        return
    await _show_preview(callback, state, config)
    await callback.answer()


@router.callback_query(TaskCreationStates.preview, F.data.startswith("draft:field:"))
async def cb_draft_edit_field(callback: CallbackQuery, state: FSMContext, config: Config) -> None:
    access = await check_user_access(config, callback.from_user)
    if not access.allowed:
        await state.clear()
        await callback.answer(access_denied_text(config, access), show_alert=True)
        return

    field = callback.data.split(":")[2]
    await state.update_data(editing_single_field=True)
    if field == "platform":
        await state.set_state(TaskCreationStates.choosing_platform)
        platforms = await db.get_active_platforms(config.db_path)
        await _edit_or_send(callback, TEXTS["step_platform"], reply_markup=platforms_choose_kb(platforms))
    elif field == "payment":
        await state.set_state(TaskCreationStates.entering_payment)
        await _edit_or_send(callback, TEXTS["step_payment"], reply_markup=cancel_kb("draft:back_preview"))
    elif field == "quantity":
        await state.set_state(TaskCreationStates.entering_quantity)
        await _edit_or_send(callback, TEXTS["step_quantity"], reply_markup=cancel_kb("draft:back_preview"))
    elif field == "description":
        await state.set_state(TaskCreationStates.entering_description)
        await _edit_or_send(
            callback,
            TEXTS["step_description"].format(max_len=config.max_description_len),
            reply_markup=cancel_kb("draft:back_preview"),
        )
    await callback.answer()


@router.callback_query(TaskCreationStates.preview, F.data == "draft:publish_now")
async def cb_publish_now(
    callback: CallbackQuery,
    state: FSMContext,
    config: Config,
    bot_username: str | None = None,
) -> None:
    access = await check_user_access(config, callback.from_user)
    if not access.allowed:
        await state.clear()
        await callback.answer(access_denied_text(config, access), show_alert=True)
        return

    data = await state.get_data()
    if not all(k in data for k in ("platform", "payment", "quantity", "description")):
        await state.clear()
        await callback.answer("Черновик пуст. Начните создание заново.", show_alert=True)
        return

    # Проверка интервала между постами
    interval = await db.get_post_interval_minutes(config.db_path, config.post_interval_minutes)
    allowed_now, next_dt = await db.get_next_available_publish_time(
        config.db_path, interval
    )
    if not allowed_now:
        rem = int((next_dt - utc_now()).total_seconds())
        warn = TEXTS["err_post_interval"].format(
            interval=interval,
            remaining=fmt_duration(rem),
            next_time=fmt_time(next_dt, config.tz),
        )
        preview = await _render_draft_preview_text(config, data)
        await _edit_or_send(callback, f"{warn}\n\n{preview}", reply_markup=task_preview_kb())
        await callback.answer(f"Интервал между постами — {interval} мин!", show_alert=True)
        return

    task = await db.create_task(
        config.db_path,
        author_id=callback.from_user.id,
        author_username=callback.from_user.username,
        author_name=callback.from_user.full_name,
        platform=data["platform"],
        payment=data["payment"],
        quantity=str(data["quantity"]),
        description=data["description"],
        status="draft",
    )

    ok, result = await publish_task_to_channel(callback.bot, config, bot_username, task)
    if not ok:
        await db.mark_task_cancelled(config.db_path, task["id"], callback.from_user.id, reason="publish_error")
        await _edit_or_send(callback, str(result), reply_markup=task_preview_kb())
        await callback.answer("Ошибка публикации", show_alert=True)
        return

    published_task = result
    assert isinstance(published_task, dict)
    await state.clear()

    link_line = (
        f'🔗 Ссылка на пост: <a href="{esc(published_task["post_url"])}">открыть в канале</a>\n'
        if published_task.get("post_url")
        else ""
    )
    auto_close = await db.get_auto_close_minutes(config.db_path, config.auto_close_minutes)
    msg_text = TEXTS["published_success"].format(
        task_id=published_task["id"],
        link_line=link_line,
        auto_close=auto_close,
        close_at=fmt_time(published_task.get("close_at"), config.tz),
    )
    await _edit_or_send(callback, msg_text, reply_markup=task_manage_kb(published_task))
    await callback.answer("Опубликовано!")


# ---------------------------------------------------------------------------
# Отложенная публикация
# ---------------------------------------------------------------------------

@router.callback_query(TaskCreationStates.preview, F.data == "draft:publish_later")
async def cb_publish_later(callback: CallbackQuery, state: FSMContext, config: Config) -> None:
    access = await check_user_access(config, callback.from_user)
    if not access.allowed:
        await state.clear()
        await callback.answer(access_denied_text(config, access), show_alert=True)
        return

    await state.set_state(TaskCreationStates.scheduling_custom_time)
    interval = await db.get_post_interval_minutes(config.db_path, config.post_interval_minutes)
    allowed_now, next_dt = await db.get_next_available_publish_time(
        config.db_path, interval, for_time=utc_now() + timedelta(minutes=1)
    )
    next_slot_label = fmt_dt(next_dt, config.tz) if not allowed_now else None
    await _edit_or_send(
        callback,
        TEXTS["schedule_prompt"].format(tz=esc(config.timezone_name)),
        reply_markup=schedule_presets_kb(next_slot_label=next_slot_label),
    )
    await callback.answer()


async def _finalize_scheduled_task(
    target: Message | CallbackQuery,
    state: FSMContext,
    config: Config,
    user,
    scheduled_utc: datetime,
) -> None:
    data = await state.get_data()
    if not all(k in data for k in ("platform", "payment", "quantity", "description")):
        await state.clear()
        err = "Черновик устарел. Начните создание заново."
        if isinstance(target, CallbackQuery):
            await target.answer(err, show_alert=True)
        else:
            await target.answer(err)
        return

    interval = await db.get_post_interval_minutes(config.db_path, config.post_interval_minutes)
    allowed, next_free = await db.get_next_available_publish_time(
        config.db_path, interval, for_time=scheduled_utc
    )
    if not allowed:
        warn = TEXTS["err_schedule_interval"].format(
            interval=interval,
            next_time=fmt_dt(next_free, config.tz),
        )
        kb = schedule_presets_kb(next_slot_label=fmt_dt(next_free, config.tz))
        if isinstance(target, CallbackQuery):
            await _edit_or_send(target, warn, reply_markup=kb)
            await target.answer(f"Конфликт интервала ({interval} мин)", show_alert=True)
        else:
            await target.answer(warn, reply_markup=kb)
        return

    task = await db.create_task(
        config.db_path,
        author_id=user.id,
        author_username=user.username,
        author_name=user.full_name,
        platform=data["platform"],
        payment=data["payment"],
        quantity=str(data["quantity"]),
        description=data["description"],
        status="scheduled",
        scheduled_at=to_iso(scheduled_utc),
    )
    await db.add_log(
        config.db_path,
        user.id,
        "task_scheduled",
        {"task_id": task["id"], "scheduled_at": task["scheduled_at"], "platform": task["platform"]},
    )
    await state.clear()

    auto_close = await db.get_auto_close_minutes(config.db_path, config.auto_close_minutes)
    reply = TEXTS["scheduled_success"].format(
        task_id=task["id"],
        scheduled_at=fmt_dt(scheduled_utc, config.tz),
        auto_close=auto_close,
    )
    if isinstance(target, CallbackQuery):
        await _edit_or_send(target, reply, reply_markup=task_manage_kb(task))
        await target.answer("Запланировано!")
    else:
        await target.answer(reply, reply_markup=task_manage_kb(task))


@router.callback_query(TaskCreationStates.scheduling_custom_time, F.data == "sched:next_slot")
async def cb_schedule_next_slot(callback: CallbackQuery, state: FSMContext, config: Config) -> None:
    access = await check_user_access(config, callback.from_user)
    if not access.allowed:
        await state.clear()
        await callback.answer(access_denied_text(config, access), show_alert=True)
        return
    interval = await db.get_post_interval_minutes(config.db_path, config.post_interval_minutes)
    _, next_dt = await db.get_next_available_publish_time(
        config.db_path, interval, for_time=utc_now() + timedelta(seconds=30)
    )
    await _finalize_scheduled_task(callback, state, config, callback.from_user, next_dt)


@router.callback_query(TaskCreationStates.scheduling_custom_time, F.data.startswith("sched:min:"))
async def cb_schedule_minutes(callback: CallbackQuery, state: FSMContext, config: Config) -> None:
    access = await check_user_access(config, callback.from_user)
    if not access.allowed:
        await state.clear()
        await callback.answer(access_denied_text(config, access), show_alert=True)
        return
    mins = int(callback.data.split(":")[2])
    target_dt = utc_now() + timedelta(minutes=mins)
    await _finalize_scheduled_task(callback, state, config, callback.from_user, target_dt)


@router.message(TaskCreationStates.scheduling_custom_time)
async def msg_schedule_custom_time(message: Message, state: FSMContext, config: Config) -> None:
    access = await check_user_access(config, message.from_user)
    if not access.allowed:
        await state.clear()
        await message.answer(access_denied_text(config, access))
        return

    parsed = parse_schedule_input(message.text or "", config.tz)
    if parsed is None:
        await message.answer(TEXTS["err_schedule_format"], reply_markup=schedule_presets_kb())
        return
    if parsed <= utc_now() + timedelta(seconds=15):
        await message.answer(TEXTS["err_schedule_past"], reply_markup=schedule_presets_kb())
        return

    await _finalize_scheduled_task(message, state, config, message.from_user, parsed)


# ---------------------------------------------------------------------------
# Мои задания и пост-публикационное управление (закрыть, ред., удалить, дубль)
# ---------------------------------------------------------------------------

@router.callback_query(F.data == "task:mine")
async def cb_my_tasks(callback: CallbackQuery, state: FSMContext, config: Config) -> None:
    access = await check_user_access(config, callback.from_user)
    if not access.allowed:
        await callback.answer(access_denied_text(config, access), show_alert=True)
        return
    await state.clear()

    author_filter = None if access.role == "owner" else callback.from_user.id
    tasks = await db.get_user_tasks(config.db_path, author_id=author_filter, limit=12)
    title = "📋 <b>Последние задания (все)</b>" if access.role == "owner" else "📋 <b>Мои задания</b>"
    if not tasks:
        body = f"{title}\n\n<i>Заданий пока нет.</i>"
    else:
        body = f"{title}\n\nВыберите задание для управления (🟢 активно, 🕒 запланировано, 🔒 закрыто):"
    await _edit_or_send(callback, body, reply_markup=my_tasks_list_kb(tasks))
    await callback.answer()


@router.callback_query(F.data.startswith("tact:view:"))
async def cb_view_task(callback: CallbackQuery, state: FSMContext, config: Config) -> None:
    access = await check_user_access(config, callback.from_user)
    if not access.allowed:
        await callback.answer(access_denied_text(config, access), show_alert=True)
        return
    await state.clear()

    task_id = int(callback.data.split(":")[2])
    task = await db.get_task(config.db_path, task_id)
    if not task or not _can_manage_task(config, callback.from_user.id, task):
        await callback.answer(TEXTS["task_not_found"], show_alert=True)
        return

    await _edit_or_send(callback, _format_task_card(task, config), reply_markup=task_manage_kb(task))
    await callback.answer()


@router.callback_query(F.data.startswith("tact:close:"))
async def cb_close_task_manual(callback: CallbackQuery, config: Config) -> None:
    access = await check_user_access(config, callback.from_user)
    if not access.allowed:
        await callback.answer(access_denied_text(config, access), show_alert=True)
        return

    task_id = int(callback.data.split(":")[2])
    task = await db.get_task(config.db_path, task_id)
    if not task or not _can_manage_task(config, callback.from_user.id, task):
        await callback.answer(TEXTS["task_not_found"], show_alert=True)
        return

    ok, err = await close_task_in_channel(
        callback.bot,
        config,
        task,
        reason="manual",
        actor_id=callback.from_user.id,
    )
    if not ok:
        await callback.answer(err or "Не удалось закрыть пост.", show_alert=True)
        return

    updated = await db.get_task(config.db_path, task_id)
    assert updated is not None
    await _edit_or_send(
        callback,
        f"{TEXTS['task_closed_manual_ok'].format(task_id=task_id)}\n\n{_format_task_card(updated, config)}",
        reply_markup=task_manage_kb(updated),
    )
    await callback.answer("Пост закрыт!")


@router.callback_query(F.data.startswith("tact:del:"))
async def cb_delete_task(callback: CallbackQuery, config: Config) -> None:
    access = await check_user_access(config, callback.from_user)
    if not access.allowed:
        await callback.answer(access_denied_text(config, access), show_alert=True)
        return

    task_id = int(callback.data.split(":")[2])
    task = await db.get_task(config.db_path, task_id)
    if not task or not _can_manage_task(config, callback.from_user.id, task):
        await callback.answer(TEXTS["task_not_found"], show_alert=True)
        return

    await delete_task_from_channel(callback.bot, config, task, actor_id=callback.from_user.id)
    author_filter = None if access.role == "owner" else callback.from_user.id
    tasks = await db.get_user_tasks(config.db_path, author_id=author_filter, limit=12)
    await _edit_or_send(
        callback,
        TEXTS["task_deleted_ok"].format(task_id=task_id),
        reply_markup=my_tasks_list_kb(tasks),
    )
    await callback.answer("Удалено")


@router.callback_query(F.data.startswith("tact:dup:"))
async def cb_duplicate_task(
    callback: CallbackQuery,
    state: FSMContext,
    config: Config,
    rate_limiter: TaskRateLimiter,
) -> None:
    access = await check_user_access(config, callback.from_user)
    if not access.allowed:
        await callback.answer(access_denied_text(config, access), show_alert=True)
        return

    if not rate_limiter.check_and_record(callback.from_user.id):
        await callback.answer(TEXTS["err_rate_limit"], show_alert=True)
        return

    task_id = int(callback.data.split(":")[2])
    task = await db.get_task(config.db_path, task_id)
    if not task or not _can_manage_task(config, callback.from_user.id, task):
        await callback.answer(TEXTS["task_not_found"], show_alert=True)
        return

    await state.clear()
    await state.update_data(
        platform=task["platform"],
        payment=task["payment"],
        quantity=task["quantity"],
        description=task["description"],
    )
    await _show_preview(callback, state, config)
    await callback.answer("Задание скопировано в предпросмотр!")


@router.callback_query(F.data.startswith("tact:edit:"))
async def cb_edit_existing_task(callback: CallbackQuery, state: FSMContext, config: Config) -> None:
    access = await check_user_access(config, callback.from_user)
    if not access.allowed:
        await callback.answer(access_denied_text(config, access), show_alert=True)
        return

    task_id = int(callback.data.split(":")[2])
    task = await db.get_task(config.db_path, task_id)
    if not task or not _can_manage_task(config, callback.from_user.id, task):
        await callback.answer(TEXTS["task_not_found"], show_alert=True)
        return
    if task["status"] not in ("published", "scheduled"):
        await callback.answer("Редактировать можно только активное или запланированное задание.", show_alert=True)
        return

    await state.set_state(TaskEditStates.choosing_field)
    await _edit_or_send(
        callback,
        f"✏️ <b>Редактирование задания #{task_id}</b>\n\nВыберите поле для изменения:",
        reply_markup=edit_existing_task_fields_kb(task_id),
    )
    await callback.answer()


@router.callback_query(F.data.startswith("tedit:"))
async def cb_edit_existing_field(callback: CallbackQuery, state: FSMContext, config: Config) -> None:
    access = await check_user_access(config, callback.from_user)
    if not access.allowed:
        await state.clear()
        await callback.answer(access_denied_text(config, access), show_alert=True)
        return

    _, raw_id, field = callback.data.split(":")
    task_id = int(raw_id)
    task = await db.get_task(config.db_path, task_id)
    if not task or not _can_manage_task(config, callback.from_user.id, task):
        await callback.answer(TEXTS["task_not_found"], show_alert=True)
        return

    await state.set_state(TaskEditStates.editing_value)
    await state.update_data(edit_task_id=task_id, edit_field=field)

    prompts = {
        "platform": "✏️ Введите новое название платформы (от 2 до 100 символов):",
        "payment": "✏️ Введите новую сумму оплаты только цифрами (символ ₽ бот добавит сам):",
        "quantity": "✏️ Введите новое количество (числом или текстом, до 100 символов):",
        "description": f"✏️ Введите новое описание (до {config.max_description_len} символов):",
    }
    await _edit_or_send(callback, prompts[field], reply_markup=cancel_kb(f"tact:view:{task_id}"))
    await callback.answer()


@router.message(TaskEditStates.editing_value)
async def msg_edit_existing_value(
    message: Message,
    state: FSMContext,
    config: Config,
    bot_username: str | None = None,
) -> None:
    access = await check_user_access(config, message.from_user)
    if not access.allowed:
        await state.clear()
        await message.answer(access_denied_text(config, access))
        return

    data = await state.get_data()
    task_id = int(data["edit_task_id"])
    field = data["edit_field"]
    task = await db.get_task(config.db_path, task_id)
    if not task or not _can_manage_task(config, message.from_user.id, task):
        await state.clear()
        await message.answer(TEXTS["task_not_found"])
        return

    raw = (message.text or "").strip()
    kwargs: dict[str, Any] = {}
    if field == "platform":
        if len(raw) < 2 or len(raw) > 100:
            await message.answer(TEXTS["err_custom_platform"], reply_markup=cancel_kb(f"tact:view:{task_id}"))
            return
        kwargs["platform"] = raw
    elif field == "payment":
        parsed_pay = parse_payment_digits(raw)
        if not parsed_pay:
            await message.answer(TEXTS["err_payment"], reply_markup=cancel_kb(f"tact:view:{task_id}"))
            return
        kwargs["payment"] = parsed_pay
    elif field == "quantity":
        if not raw or len(raw) > 100:
            await message.answer(TEXTS["err_quantity"], reply_markup=cancel_kb(f"tact:view:{task_id}"))
            return
        kwargs["quantity"] = raw
    elif field == "description":
        if not raw:
            await message.answer(TEXTS["err_description_empty"], reply_markup=cancel_kb(f"tact:view:{task_id}"))
            return
        if len(raw) > config.max_description_len:
            await message.answer(
                TEXTS["err_description_long"].format(length=len(raw), max_len=config.max_description_len),
                reply_markup=cancel_kb(f"tact:view:{task_id}"),
            )
            return
        kwargs["description"] = raw

    updated = await db.update_task_fields(config.db_path, task_id, **kwargs)
    assert updated is not None
    await db.add_log(
        config.db_path,
        message.from_user.id,
        "task_edited",
        {"task_id": task_id, "field": field},
    )

    err_note = ""
    if updated["status"] == "published":
        ok, err = await update_published_task_in_channel(message.bot, config, bot_username, updated)
        if not ok and err:
            err_note = f"\n\n{err}"

    await state.clear()
    await message.answer(
        f"{TEXTS['task_updated_ok'].format(task_id=task_id)}{err_note}\n\n{_format_task_card(updated, config)}",
        reply_markup=task_manage_kb(updated),
        disable_web_page_preview=True,
    )
