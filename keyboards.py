from datetime import tzinfo
from typing import Any

from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

from config import Config
from texts import TEXTS, fmt_admin_button_label, fmt_dt


# ---------------------------------------------------------------------------
# Главное меню (владелец и админ)
# ---------------------------------------------------------------------------

def owner_main_menu_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text=TEXTS["btn_add_admin"], callback_data="own:add_admin"),
                InlineKeyboardButton(text=TEXTS["btn_list_admins"], callback_data="own:list_admins"),
            ],
            [
                InlineKeyboardButton(text=TEXTS["btn_extend_admin"], callback_data="own:extend_admin"),
                InlineKeyboardButton(text=TEXTS["btn_revoke_admin"], callback_data="own:revoke_admin"),
            ],
            [
                InlineKeyboardButton(text=TEXTS["btn_manage_channel"], callback_data="own:channel"),
                InlineKeyboardButton(text=TEXTS["btn_manage_platforms"], callback_data="own:platforms"),
            ],
            [
                InlineKeyboardButton(text=TEXTS["btn_logs"], callback_data="own:logs:stats"),
            ],
            [
                InlineKeyboardButton(text=TEXTS["btn_create_task"], callback_data="task:new"),
                InlineKeyboardButton(text=TEXTS["btn_my_tasks"], callback_data="task:mine"),
            ],
        ]
    )


def admin_main_menu_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text=TEXTS["btn_create_task"], callback_data="task:new")],
            [InlineKeyboardButton(text=TEXTS["btn_my_tasks"], callback_data="task:mine")],
        ]
    )


def cancel_kb(back_cb: str = "menu:main") -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text=TEXTS["btn_cancel"], callback_data=back_cb)]
        ]
    )


# ---------------------------------------------------------------------------
# Посты в канале (по скриншотам)
# ---------------------------------------------------------------------------

def channel_active_post_kb(
    task_id: int,
    respond_url: str,
) -> InlineKeyboardMarkup:
    """
    2 кнопки сверху-вниз по скриншоту 1:
    1. Синяя кнопка «Откликнуться» (ссылка на чат с админом)
    2. Кнопка «Не могу писать» (callback -> перенаправляет в бота и шлёт уведомление админу)
    """
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text=TEXTS["btn_channel_respond"],
                    url=respond_url,
                    style="primary",
                )
            ],
            [
                InlineKeyboardButton(
                    text=TEXTS["btn_channel_cant_write"],
                    callback_data=f"cw:{task_id}",
                )
            ],
        ]
    )


def channel_closed_post_kb(config: Config) -> InlineKeyboardMarkup:
    """
    3 кнопки по скриншоту 2 и уточнениям в ТЗ:
    1. Посередине сверху: «Как брать задания?»
    2. Слева снизу: «Выплаты»
    3. Справа снизу: «Тех. Поддержка»
    """
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text=TEXTS["btn_closed_how_to"],
                    url=config.how_to_take_url,
                )
            ],
            [
                InlineKeyboardButton(
                    text=TEXTS["btn_closed_payments"],
                    url=config.payments_url,
                ),
                InlineKeyboardButton(
                    text=TEXTS["btn_closed_support"],
                    url=config.support_url,
                ),
            ],
        ]
    )


# ---------------------------------------------------------------------------
# Создание / редактирование заданий (админ)
# ---------------------------------------------------------------------------

def platforms_choose_kb(platforms: list[dict[str, Any]]) -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = []
    row: list[InlineKeyboardButton] = []
    for p in platforms:
        row.append(InlineKeyboardButton(text=p["name"], callback_data=f"plat:pick:{p['id']}"))
        if len(row) == 2:
            rows.append(row)
            row = []
    if row:
        rows.append(row)
    rows.append([InlineKeyboardButton(text=TEXTS["step_platform_other_btn"], callback_data="plat:other")])
    rows.append([InlineKeyboardButton(text=TEXTS["btn_cancel"], callback_data="task:cancel")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def task_preview_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text=TEXTS["btn_publish_now"], callback_data="draft:publish_now", style="primary")],
            [InlineKeyboardButton(text=TEXTS["btn_publish_later"], callback_data="draft:publish_later")],
            [
                InlineKeyboardButton(text=TEXTS["btn_edit_draft"], callback_data="draft:edit"),
                InlineKeyboardButton(text=TEXTS["btn_cancel"], callback_data="task:cancel"),
            ],
        ]
    )


def draft_edit_fields_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="Платформа", callback_data="draft:field:platform"),
                InlineKeyboardButton(text="Оплата", callback_data="draft:field:payment"),
            ],
            [
                InlineKeyboardButton(text="Количество", callback_data="draft:field:quantity"),
                InlineKeyboardButton(text="Описание", callback_data="draft:field:description"),
            ],
            [InlineKeyboardButton(text="⬅️ Назад к предпросмотру", callback_data="draft:back_preview")],
        ]
    )


def schedule_presets_kb(next_slot_label: str | None = None) -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = []
    if next_slot_label:
        rows.append(
            [
                InlineKeyboardButton(
                    text=f"⚡ Ближайший свободный слот ({next_slot_label})",
                    callback_data="sched:next_slot",
                    style="primary",
                )
            ]
        )
    rows.extend(
        [
            [
                InlineKeyboardButton(text="Через 20 мин", callback_data="sched:min:20"),
                InlineKeyboardButton(text="Через 30 мин", callback_data="sched:min:30"),
            ],
            [
                InlineKeyboardButton(text="Через 1 час", callback_data="sched:min:60"),
                InlineKeyboardButton(text="Через 2 часа", callback_data="sched:min:120"),
            ],
            [InlineKeyboardButton(text="⬅️ Назад к предпросмотру", callback_data="draft:back_preview")],
        ]
    )
    return InlineKeyboardMarkup(inline_keyboard=rows)


def task_manage_kb(task: dict[str, Any]) -> InlineKeyboardMarkup:
    task_id = task["id"]
    status = task["status"]
    rows: list[list[InlineKeyboardButton]] = []
    if status == "published":
        rows.append(
            [InlineKeyboardButton(text="🔒 Закрыть пост сейчас", callback_data=f"tact:close:{task_id}", style="danger")]
        )
        rows.append(
            [
                InlineKeyboardButton(text="✏️ Редактировать", callback_data=f"tact:edit:{task_id}"),
                InlineKeyboardButton(text="🗑 Удалить пост", callback_data=f"tact:del:{task_id}"),
            ]
        )
    elif status == "scheduled":
        rows.append(
            [
                InlineKeyboardButton(text="✏️ Редактировать", callback_data=f"tact:edit:{task_id}"),
                InlineKeyboardButton(text="🗑 Отменить публикацию", callback_data=f"tact:del:{task_id}"),
            ]
        )
    rows.append([InlineKeyboardButton(text="📋 Дублировать задание", callback_data=f"tact:dup:{task_id}")])
    rows.append([InlineKeyboardButton(text="📋 Мои задания", callback_data="task:mine")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def my_tasks_list_kb(tasks: list[dict[str, Any]]) -> InlineKeyboardMarkup:
    status_icons = {
        "published": "🟢",
        "scheduled": "🕒",
        "closed": "🔒",
    }
    rows: list[list[InlineKeyboardButton]] = []
    for t in tasks:
        icon = status_icons.get(t["status"], "•")
        title = f"{icon} #{t['id']} {t['platform']} — {t['payment']}"
        if len(title) > 55:
            title = title[:52] + "..."
        rows.append([InlineKeyboardButton(text=title, callback_data=f"tact:view:{t['id']}")])
    rows.append([InlineKeyboardButton(text=TEXTS["btn_create_task"], callback_data="task:new")])
    rows.append([InlineKeyboardButton(text=TEXTS["btn_back_menu"], callback_data="menu:main")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def edit_existing_task_fields_kb(task_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="Платформа", callback_data=f"tedit:{task_id}:platform"),
                InlineKeyboardButton(text="Оплата", callback_data=f"tedit:{task_id}:payment"),
            ],
            [
                InlineKeyboardButton(text="Количество", callback_data=f"tedit:{task_id}:quantity"),
                InlineKeyboardButton(text="Описание", callback_data=f"tedit:{task_id}:description"),
            ],
            [InlineKeyboardButton(text="⬅️ Назад к заданию", callback_data=f"tact:view:{task_id}")],
        ]
    )


def cant_write_admin_notify_kb(executor_id: int, executor_username: str | None) -> InlineKeyboardMarkup:
    url = f"https://t.me/{executor_username.lstrip('@')}" if executor_username else f"tg://user?id={executor_id}"
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="💬 Написать исполнителю", url=url, style="primary")]
        ]
    )


# ---------------------------------------------------------------------------
# Панель владельца
# ---------------------------------------------------------------------------

def admins_list_kb(has_inactive: bool = False) -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = [
        [
            InlineKeyboardButton(text=TEXTS["btn_refresh"], callback_data="own:list_admins"),
            InlineKeyboardButton(text=TEXTS["btn_add_admin"], callback_data="own:add_admin"),
        ],
        [
            InlineKeyboardButton(text=TEXTS["btn_extend_admin"], callback_data="own:extend_admin"),
            InlineKeyboardButton(text=TEXTS["btn_revoke_admin"], callback_data="own:revoke_admin"),
        ],
    ]
    if has_inactive:
        rows.append(
            [InlineKeyboardButton(text="🗑 Удалить истёкшего из истории", callback_data="own:del_history_pick")]
        )
    rows.append([InlineKeyboardButton(text=TEXTS["btn_back_menu"], callback_data="menu:main")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def pick_admin_for_extend_kb(admins: list[dict[str, Any]], tz: tzinfo) -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = []
    for a in admins:
        label = fmt_admin_button_label(a.get("user_id"), a.get("username"))
        exp_str = fmt_dt(a.get("expires_at"), tz, with_time=False)
        if a.get("_effective_active"):
            btn_text = f"🟢 {label} — до {exp_str}"
        else:
            btn_text = f"🔴 {label} — истёк {exp_str}"
        rows.append([InlineKeyboardButton(text=btn_text, callback_data=f"own:ext_pick:{a['id']}")])
    rows.append([InlineKeyboardButton(text=TEXTS["btn_back_menu"], callback_data="menu:main")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def pick_admin_for_revoke_kb(admins: list[dict[str, Any]], tz: tzinfo) -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = []
    for a in admins:
        label = fmt_admin_button_label(a.get("user_id"), a.get("username"))
        exp_str = fmt_dt(a.get("expires_at"), tz, with_time=False)
        rows.append([InlineKeyboardButton(text=f"{label} — до {exp_str}", callback_data=f"own:rev_pick:{a['id']}")])
    rows.append([InlineKeyboardButton(text=TEXTS["btn_back_menu"], callback_data="menu:main")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def revoke_confirm_kb(record_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="✅ Да, снять", callback_data=f"own:rev_yes:{record_id}", style="danger"),
                InlineKeyboardButton(text="❌ Нет", callback_data="own:revoke_admin"),
            ]
        ]
    )


def pick_admin_for_delete_history_kb(admins: list[dict[str, Any]]) -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = []
    for a in admins:
        if a.get("_effective_active"):
            continue
        label = fmt_admin_button_label(a.get("user_id"), a.get("username"))
        rows.append([InlineKeyboardButton(text=f"🗑 {label}", callback_data=f"own:del_hist:{a['id']}")])
    rows.append([InlineKeyboardButton(text="⬅️ К списку админов", callback_data="own:list_admins")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def channel_manage_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="✏️ Изменить канал", callback_data="own:set_channel")],
            [
                InlineKeyboardButton(text="⏱ Интервал постов", callback_data="own:edit_interval"),
                InlineKeyboardButton(text="🔒 Автозакрытие", callback_data="own:edit_autoclose"),
            ],
            [
                InlineKeyboardButton(text="📝 Изменить шаблон", callback_data="own:edit_tpl"),
                InlineKeyboardButton(text="🔄 Сбросить шаблон", callback_data="own:reset_tpl"),
            ],
            [InlineKeyboardButton(text="🏷 Подпись / хэштеги", callback_data="own:edit_footer")],
            [InlineKeyboardButton(text=TEXTS["btn_back_menu"], callback_data="menu:main")],
        ]
    )


def interval_presets_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="0 мин (выкл)", callback_data="own:set_interval:0"),
                InlineKeyboardButton(text="5 мин", callback_data="own:set_interval:5"),
                InlineKeyboardButton(text="10 мин", callback_data="own:set_interval:10"),
            ],
            [
                InlineKeyboardButton(text="20 мин", callback_data="own:set_interval:20"),
                InlineKeyboardButton(text="30 мин", callback_data="own:set_interval:30"),
                InlineKeyboardButton(text="60 мин", callback_data="own:set_interval:60"),
            ],
            [InlineKeyboardButton(text=TEXTS["btn_cancel"], callback_data="own:channel")],
        ]
    )


def autoclose_presets_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="1 мин (тест)", callback_data="own:set_autoclose:1"),
                InlineKeyboardButton(text="30 мин", callback_data="own:set_autoclose:30"),
                InlineKeyboardButton(text="60 мин", callback_data="own:set_autoclose:60"),
            ],
            [
                InlineKeyboardButton(text="90 мин", callback_data="own:set_autoclose:90"),
                InlineKeyboardButton(text="120 мин", callback_data="own:set_autoclose:120"),
                InlineKeyboardButton(text="180 мин", callback_data="own:set_autoclose:180"),
            ],
            [InlineKeyboardButton(text=TEXTS["btn_cancel"], callback_data="own:channel")],
        ]
    )


def platforms_manage_kb(platforms: list[dict[str, Any]]) -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = []
    for p in platforms:
        rows.append(
            [InlineKeyboardButton(text=f"🗑 {p['name']}", callback_data=f"own:plat_del:{p['id']}")]
        )
    rows.append([InlineKeyboardButton(text="➕ Добавить платформу", callback_data="own:plat_add")])
    rows.append([InlineKeyboardButton(text=TEXTS["btn_back_menu"], callback_data="menu:main")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def logs_tabs_kb(active_tab: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text=("• " if active_tab == "stats" else "") + "📊 День / Неделя",
                    callback_data="own:logs:stats",
                ),
                InlineKeyboardButton(
                    text=("• " if active_tab == "pubs" else "") + "📰 Публикации",
                    callback_data="own:logs:pubs",
                ),
            ],
            [
                InlineKeyboardButton(
                    text=("• " if active_tab == "admin" else "") + "🛡 Админка",
                    callback_data="own:logs:admin",
                ),
                InlineKeyboardButton(
                    text=TEXTS["btn_refresh"],
                    callback_data=f"own:logs:{active_tab}",
                ),
            ],
            [InlineKeyboardButton(text=TEXTS["btn_back_menu"], callback_data="menu:main")],
        ]
    )
