import html
from datetime import datetime, timezone, tzinfo

# Шаблон активного поста по скриншоту 1
DEFAULT_POST_TEMPLATE = (
    "<b>НОВОЕ ЗАДАНИЕ!</b>\n"
    "\n"
    "▸ <b>Платформа:</b> {platform}\n"
    "▸ <b>Вознаграждение:</b> {payment}\n"
    "▸ <b>Описание:</b> {description}\n"
    "\n"
    "▸  <b>Для вашей безопасности:</b>\n"
    "<blockquote>Выполняйте только то, что описано в посте! "
    "Если вам предлагают другое задание - сообщите в поддержку.</blockquote>"
)

# Шаблон закрытого поста по скриншоту 2
DEFAULT_CLOSED_TEMPLATE = (
    "🔒 <b>Задание закончилось!</b>\n"
    "<b>Дождитесь нового поста, чтобы откликнуться</b>\n"
    "\n"
    "Не успеваете брать задания?\n"
    "Включите уведомления и получайте их первыми!"
)

DEFAULT_PLATFORMS = (
    "Яндекс Карты",
    "2ГИС",
    "ВКонтакте",
    "Авито",
    "Google Карты",
)

TEXTS: dict[str, str] = {
    # Доступ
    "access_denied": "🚫 Доступ запрещен. Обратитесь к {contact}",
    "access_expired": "🚫 Доступ не выдан / срок действия истёк. Обратитесь к {contact}",
    "owner_only": "🚫 Эта функция доступна только владельцу бота.",
    "admin_expired_notify": (
        "⏰ Ваш доступ к боту истёк.\n"
        "Обратитесь к владельцу ({contact}) для продления."
    ),
    "admin_revoked_notify": (
        "🚫 Ваш доступ администратора был снят владельцем.\n"
        "По вопросам обращайтесь к {contact}."
    ),
    "admin_added_notify": (
        "✅ Вам выдан доступ администратора в боте публикаций!\n"
        "Срок действия: до <b>{expires_at}</b>.\n\n"
        "🔔 Чтобы получать отклики исполнителей со спамблоком («Не могу писать»), "
        "перейдите в @{spamblock_bot} и нажмите /start.\n\n"
        "Нажмите /start здесь, чтобы открыть меню."
    ),
    "admin_extended_notify": (
        "⏳ Ваш доступ администратора продлён на <b>{days} дн.</b>\n"
        "Новый срок действия: до <b>{expires_at}</b>."
    ),

    # Меню
    "owner_menu": (
        "👑 <b>Панель владельца</b>\n\n"
        "📢 Канал: {channel_display}\n"
        "👥 Активных админов: <b>{active_admins}</b>\n"
        "⏱ Интервал между постами: <b>{interval} мин</b> | Автозакрытие: <b>{auto_close} мин</b>\n\n"
        "Выберите действие:"
    ),
    "admin_menu": (
        "👋 <b>Меню администратора</b>\n\n"
        "⏳ Ваш доступ активен до: <b>{expires_at}</b>\n"
        "⏱ Интервал между постами: <b>{interval} мин</b>\n"
        "🔔 Отклики «Не могу писать» приходят в @{spamblock_bot} (нажмите там /start один раз)\n"
        "{cooldown_note}"
        "\nВыберите действие:"
    ),
    "cooldown_active_note": "⚠️ До следующей возможной публикации в канал: <b>{remaining}</b> (в {next_time}).\n",
    "no_username_warning": (
        "⚠️ У вашего аккаунта Telegram не указан @username — кнопка «Откликнуться» "
        "может работать хуже для пользователей с ограничениями приватности. "
        "Рекомендуем задать @username в настройках Telegram.\n"
    ),

    # Кнопки главного меню
    "btn_create_task": "📝 Создать задание",
    "btn_my_tasks": "📋 Мои задания",
    "btn_add_admin": "➕ Добавить админа",
    "btn_list_admins": "👥 Список администрации",
    "btn_extend_admin": "⏳ Продлить админку",
    "btn_revoke_admin": "🚫 Снять админку",
    "btn_manage_channel": "📢 Управление каналом",
    "btn_manage_platforms": "🗂 Управление платформами",
    "btn_logs": "📊 Логи публикаций",
    "btn_back_menu": "⬅️ Назад в меню",
    "btn_cancel": "❌ Отмена",
    "btn_refresh": "🔄 Обновить",

    # Кнопки постов в канале
    "btn_channel_respond": "Откликнуться",
    "btn_channel_cant_write": "Не могу писать",
    "btn_closed_how_to": "Как брать задания?",
    "btn_closed_payments": "Выплаты",
    "btn_closed_support": "Тех. Поддержка",

    # Шаги создания задания
    "step_platform": "<b>Шаг 1 из 4. Платформа</b>\n\nВыберите платформу из списка или нажмите «Другое»:",
    "step_platform_other_btn": "✏️ Другое",
    "step_custom_platform": "✏️ Введите название платформы вручную (от 2 до 100 символов):",
    "err_custom_platform": "⚠️ Название платформы должно содержать от 2 до 100 символов. Попробуйте ещё раз:",
    "step_payment": (
        "<b>Шаг 2 из 4. Оплата</b>\n\n"
        "Укажите сумму вознаграждения числом (например: <code>300</code>):"
    ),
    "err_payment": "⚠️ Введите сумму оплаты только цифрами (целое число больше 0, например: <code>300</code>):",
    "step_quantity": (
        "<b>Шаг 3 из 4. Количество</b>\n\n"
        "Укажите количество выполнений (можно числом или текстом, например: <code>10</code> или <code>до 20 человек</code>):"
    ),
    "err_quantity": "⚠️ Количество не может быть пустым и должно быть не длиннее 100 символов. Введите снова:",
    "step_description": (
        "<b>Шаг 4 из 4. Описание</b>\n\n"
        "Введите описание задания (до {max_len} символов):"
    ),
    "err_description_empty": "⚠️ Описание не может быть пустым. Введите текст описания:",
    "err_description_long": "⚠️ Описание слишком длинное ({length} символов). Максимум — {max_len}. Сократите текст:",
    "preview_header": (
        "👁 <b>Предпросмотр поста</b>\n"
        "<i>Количество: {quantity}</i>\n"
        "━━━━━━━━━━━━━━━━━━━━\n"
        "{post_body}\n"
        "━━━━━━━━━━━━━━━━━━━━\n"
        "Выберите действие:"
    ),
    "btn_publish_now": "✅ Опубликовать сейчас",
    "btn_publish_later": "🕒 Опубликовать позже",
    "btn_edit_draft": "✏️ Изменить",
    "draft_cancelled": "❌ Создание задания отменено.",
    "choose_edit_field": "✏️ Что вы хотите изменить?",

    # Ограничения / ошибки публикации
    "err_rate_limit": "⏳ Слишком много попыток создания заданий. Подождите минуту и попробуйте снова.",
    "err_post_interval": (
        "⏳ <b>Интервал между постами — {interval} минут.</b>\n"
        "Последний пост был опубликован недавно.\n"
        "Следующая публикация возможна через <b>{remaining}</b> (в <b>{next_time}</b>).\n\n"
        "Вы можете нажать «🕒 Опубликовать позже» и выбрать ближайший слот."
    ),
    "err_no_channel": (
        "⚠️ Канал публикации ещё не настроен.\n"
        "Владелец должен указать его в разделе «📢 Управление каналом» или командой /set_channel."
    ),
    "err_channel_publish": (
        "❌ Не удалось опубликовать пост в канал.\n"
        "Причина: <code>{error}</code>\n\n"
        "Проверьте, что бот добавлен в канал как администратор с правом публикации и редактирования сообщений."
    ),

    # Успешная публикация / закрытие / управление постом
    "published_success": (
        "✅ <b>Задание #{task_id} опубликовано!</b>\n"
        "{link_line}"
        "⏳ Пост автоматически закроется через {auto_close} мин (в <b>{close_at}</b>).\n\n"
        "Вы можете закрыть пост вручную в любой момент кнопкой ниже:"
    ),
    "scheduled_success": (
        "🕒 <b>Задание #{task_id} запланировано!</b>\n"
        "📅 Время публикации: <b>{scheduled_at}</b>\n"
        "⏳ После публикации пост автоматически закроется через {auto_close} мин."
    ),
    "schedule_prompt": (
        "🕒 <b>Отложенная публикация</b>\n\n"
        "Выберите время публикации (часовой пояс: <code>{tz}</code>) "
        "или введите вручную в формате <code>ЧЧ:ММ</code>:"
    ),
    "err_schedule_format": (
        "⚠️ Не удалось распознать время.\n"
        "Используйте формат <code>ЧЧ:ММ</code> (например: <code>21:30</code>):"
    ),
    "err_schedule_past": "⚠️ Указанное время уже в прошлом. Введите будущее время:",
    "err_schedule_interval": (
        "⚠️ На это время уже запланирован или недавно опубликован другой пост.\n"
        "Интервал между постами — <b>{interval} мин</b>. Ближайшее свободное время: <b>{next_time}</b>."
    ),
    "task_closed_manual_ok": "🔒 Пост по заданию #{task_id} успешно закрыт.",
    "task_closed_auto_notify": "🔒 Задание #{task_id} ({platform}) автоматически закрыто по истечении {auto_close} минут.",
    "task_already_closed": "ℹ️ Задание #{task_id} уже закрыто.",
    "task_deleted_ok": "🗑 Задание #{task_id} удалено.",
    "task_updated_ok": "✅ Задание #{task_id} обновлено!",
    "task_not_found": "⚠️ Задание не найдено или у вас нет прав на управление им.",

    # Кнопка "Не могу писать" (спамблок)
    "cw_task_closed": "🔒 Это задание уже закрыто. Дождитесь нового поста в канале!",
    "cw_channel_alert_sent": (
        "✅ Ваш отклик передан автору задания!\n"
        "Администратор получил уведомление о спамблоке и скоро напишет вам сам."
    ),
    "cw_channel_alert_duplicate": (
        "ℹ️ Вы уже отправляли отклик по этому заданию.\n"
        "Ожидайте — администратор уже получил уведомление."
    ),
    "cw_sent_to_executor": (
        "✅ <b>Ваш отклик передан автору задания!</b>\n\n"
        "Администратор получил уведомление о спамблоке и скоро напишет вам сам."
    ),
    "cw_duplicate_executor": (
        "ℹ️ Вы уже отправляли запрос по этому заданию.\n"
        "Ожидайте — автор задания уже получил уведомление."
    ),
    "cw_notify_admin": (
        "📩 <b>Отклик на задание #{task_id} (Спамблок)</b>\n\n"
        "Исполнитель {executor_display} откликнулся на ваше задание, "
        "но у него спамблок и он не может написать первым.\n\n"
        "▸ <b>Платформа:</b> {platform}\n"
        "▸ <b>Вознаграждение:</b> {payment}\n\n"
        "Напишите этому исполнителю сами 👇"
    ),
    "cw_admin_start_spamblock_hint": (
        "⚠️ По вашему заданию <b>#{task_id}</b> исполнитель нажал «Не могу писать», "
        "но @{spamblock_bot} не смог доставить вам уведомление.\n\n"
        "Перейдите в @{spamblock_bot} и нажмите <b>/start</b>, чтобы получать отклики со спамблоком."
    ),
    "spamblock_start_admin": (
        "✅ <b>Уведомления «Не могу писать» подключены!</b>\n\n"
        "Когда исполнитель со спамблоком нажмёт «Не могу писать» под вашим заданием в канале, "
        "уведомление с его контактами придёт прямо сюда."
    ),
    "spamblock_start_user": (
        "👋 <b>Бот для откликов при спамблоке</b>\n\n"
        "Если у вас спамблок и вы не можете написать заказчику первым — "
        "просто нажмите кнопку <b>«Не могу писать»</b> под нужным заданием в канале, "
        "и мы сразу передадим ваши контакты администратору."
    ),

    # Панель владельца — админы
    "ask_add_admin": (
        "➕ <b>Добавление администратора</b>\n\n"
        "Отправьте <code>user_id</code> (например, <code>123456789</code>) "
        "или <code>@username</code> пользователя, которому нужно выдать доступ:"
    ),
    "err_invalid_admin_input": (
        "⚠️ Введите корректный числовой <code>user_id</code> или <code>@username</code> "
        "(минимум 3 символа, латиница/цифры/подчёркивание):"
    ),
    "err_cannot_add_owner": "ℹ️ Этот пользователь уже является владельцем бота.",
    "admin_already_active": "ℹ️ Пользователь {label} уже является админом, срок истекает <b>{expires_at}</b>.",
    "admin_added_ok": (
        "✅ Пользователь {label} добавлен в администрацию.\n"
        "Срок действия: <b>{days} дн.</b>, до <b>{expires_at}</b>."
    ),
    "admins_list_empty": "👥 Админов пока нет. Нажмите «➕ Добавить админа».",
    "admins_list_header": "👥 <b>Список администрации</b>\n\n{rows}",
    "extend_choose_admin": "⏳ <b>Продление админки</b>\n\nВыберите администратора для продления:",
    "extend_ask_days": (
        "⏳ Выбран: <b>{label}</b> ({status_text})\n\n"
        "На сколько дней продлить? Отправьте целое число от 1 до {max_days} (например: <code>7</code>, <code>14</code>, <code>30</code>):"
    ),
    "err_extend_days": "⚠️ Введите целое число от 1 до {max_days}:",
    "extend_ok": "✅ Админ {label} продлён на <b>{days} дн.</b>\nНовый срок: <b>{expires_at}</b>.",
    "revoke_choose_admin": "🚫 <b>Снятие админки</b>\n\nВыберите активного администратора:",
    "revoke_no_active": "ℹ️ Активных администраторов сейчас нет.",
    "revoke_confirm": "⚠️ Точно снять доступ у <b>{label}</b>?",
    "revoke_ok": "✅ Доступ администратора {label} снят.",
    "delete_history_ok": "🗑 Запись администратора {label} удалена из списка.",

    # Панель владельца — канал, платформы, шаблоны
    "channel_panel": (
        "📢 <b>Управление каналом</b>\n\n"
        "Текущий канал: {channel_info}\n"
        "Права бота: {perms_info}\n"
        "Подпись/хэштеги: {footer_info}\n"
        "Интервал постов: <b>{interval} мин</b> | Автозакрытие: <b>{auto_close} мин</b>"
    ),
    "ask_set_channel": (
        "📢 <b>Настройка канала публикации</b>\n\n"
        "Отправьте ID канала (например, <code>-1001234567890</code>), "
        "его <code>@username</code> или просто <b>перешлите любое сообщение</b> из нужного канала:"
    ),
    "channel_set_ok": (
        "✅ Канал публикации обновлён: {channel_info}\n"
        "Статус прав бота: {perms_info}"
    ),
    "err_channel_invalid": "⚠️ Не удалось найти канал <code>{raw}</code>. Убедитесь, что бот добавлен в канал и указан корректный ID или @username.",
    "platforms_panel": (
        "🗂 <b>Управление платформами</b>\n\n"
        "Нажмите на платформу, чтобы удалить её, или добавьте новую:"
    ),
    "ask_add_platform": "➕ Введите название новой платформы (от 2 до 60 символов):",
    "err_platform_name": "⚠️ Название должно быть от 2 до 60 символов. Попробуйте снова:",
    "platform_added_ok": "✅ Платформа <b>{name}</b> добавлена.",
    "platform_deleted_ok": "🗑 Платформа <b>{name}</b> удалена.",
    "ask_edit_template": (
        "📝 <b>Редактирование шаблона поста</b>\n\n"
        "Доступные переменные:\n"
        "<code>{platform}</code> — платформа\n"
        "<code>{payment}</code> — оплата/вознаграждение\n"
        "<code>{quantity}</code> — количество\n"
        "<code>{description}</code> — описание\n\n"
        "Поддерживается HTML-разметка (<code>&lt;b&gt;</code>, <code>&lt;i&gt;</code>, <code>&lt;blockquote&gt;</code>).\n"
        "Отправьте новый шаблон:"
    ),
    "template_saved": "✅ Шаблон поста обновлён!",
    "template_reset": "🔄 Шаблон поста сброшен к стандартному (по скриншоту).",
    "ask_edit_footer": (
        "🏷 <b>Подпись / хэштеги в конце поста</b>\n\n"
        "Текущее значение: {current}\n\n"
        "Отправьте новый текст подписи/хэштегов (или отправьте <code>-</code> чтобы убрать подпись):"
    ),
    "footer_saved": "✅ Подпись/хэштеги обновлены.",
    "ask_edit_interval": (
        "⏱ <b>Интервал между постами</b>\n\n"
        "Текущее значение: <b>{current} мин</b>\n\n"
        "Выберите пресет ниже или отправьте своё число в минутах "
        "(целое от <code>0</code> до <code>1440</code>; <code>0</code> — отключить интервал):"
    ),
    "err_edit_interval": "⚠️ Введите целое число минут от <code>0</code> до <code>1440</code>:",
    "interval_saved": "✅ Интервал между постами обновлён: <b>{minutes} мин</b>.",
    "ask_edit_auto_close": (
        "🔒 <b>Время автозакрытия постов</b>\n\n"
        "Текущее значение: <b>{current} мин</b>\n\n"
        "Выберите пресет ниже или отправьте своё число в минутах "
        "(целое от <code>1</code> до <code>10080</code>, например <code>90</code>):"
    ),
    "err_edit_auto_close": "⚠️ Введите целое число минут от <code>1</code> до <code>10080</code>:",
    "auto_close_saved": "✅ Время автозакрытия постов обновлено: <b>{minutes} мин</b> (применится к новым публикациям).",
}


def esc(value: object) -> str:
    return html.escape(str(value), quote=True)


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def to_iso(dt: datetime) -> str:
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc).isoformat()


def from_iso(value: str | None) -> datetime | None:
    if not value:
        return None
    dt = datetime.fromisoformat(value)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


def fmt_dt(dt_or_iso: datetime | str | None, tz: tzinfo, with_time: bool = True) -> str:
    if dt_or_iso is None:
        return "—"
    dt = from_iso(dt_or_iso) if isinstance(dt_or_iso, str) else dt_or_iso
    if dt is None:
        return "—"
    local_dt = dt.astimezone(tz)
    return local_dt.strftime("%d.%m.%Y %H:%M" if with_time else "%d.%m.%Y")


def fmt_time(dt_or_iso: datetime | str | None, tz: tzinfo) -> str:
    if dt_or_iso is None:
        return "—"
    dt = from_iso(dt_or_iso) if isinstance(dt_or_iso, str) else dt_or_iso
    if dt is None:
        return "—"
    return dt.astimezone(tz).strftime("%H:%M")


def fmt_duration(seconds: int) -> str:
    seconds = max(0, int(seconds))
    mins, secs = divmod(seconds, 60)
    hours, mins = divmod(mins, 60)
    parts: list[str] = []
    if hours:
        parts.append(f"{hours} ч.")
    if mins:
        parts.append(f"{mins} мин.")
    if secs and not hours:
        parts.append(f"{secs} сек.")
    return " ".join(parts) or "меньше минуты"


def fmt_admin_label(user_id: int | None, username: str | None) -> str:
    clean_un = username.lstrip("@") if username else None
    if clean_un and user_id:
        return f"@{esc(clean_un)} (ID: <code>{user_id}</code>)"
    if clean_un:
        return f"@{esc(clean_un)} (ожидает /start)"
    if user_id:
        return f"ID: <code>{user_id}</code>"
    return "Неизвестный пользователь"


def fmt_admin_button_label(user_id: int | None, username: str | None) -> str:
    clean_un = username.lstrip("@") if username else None
    if clean_un and user_id:
        return f"@{clean_un} ({user_id})"
    if clean_un:
        return f"@{clean_un}"
    if user_id:
        return f"ID: {user_id}"
    return "Неизвестный"


def render_task_post(
    template: str,
    platform: str,
    payment: str,
    quantity: str | int,
    description: str,
    footer: str = "",
    max_length: int = 4096,
) -> str:
    safe_platform = esc(platform)
    safe_payment = esc(payment)
    safe_quantity = esc(quantity)
    safe_description = esc(description)

    class _SafeDict(dict):
        def __missing__(self, key: str) -> str:
            return "{" + key + "}"

    mapping = _SafeDict(
        platform=safe_platform,
        payment=safe_payment,
        quantity=safe_quantity,
        description=safe_description,
    )
    body = template.format_map(mapping)
    clean_footer = footer.strip()
    if clean_footer:
        body = f"{body}\n\n{clean_footer}"

    if len(body) > max_length:
        # Корректно укорачиваем описание, если итоговый HTML вышел за лимит Telegram
        overflow = len(body) - max_length + 3
        trimmed_desc = safe_description[: max(0, len(safe_description) - overflow)].rstrip() + "..."
        mapping["description"] = trimmed_desc
        body = template.format_map(mapping)
        if clean_footer:
            body = f"{body}\n\n{clean_footer}"
        if len(body) > max_length:
            body = body[: max_length - 3].rstrip() + "..."

    return body
