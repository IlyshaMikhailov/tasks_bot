import logging

from aiogram import Bot, Router
from aiogram.filters import CommandObject, CommandStart
from aiogram.types import Message

import database as db
from config import Config
from services import check_user_access, send_cant_write_notification
from texts import TEXTS

logger = logging.getLogger("tasks_bot.spamblock")
router = Router(name="spamblock")


@router.message(CommandStart())
async def cmd_spamblock_start(
    message: Message,
    command: CommandObject,
    config: Config,
    admin_bot: Bot | None = None,
) -> None:
    """
    Обработчик /start для @aqua_spamblock_bot:
    - /start cw_<task_id> — передаёт отклик исполнителя со спамблоком автору задания.
    - Обычный /start от админа/владельца — активирует получение уведомлений.
    - Обычный /start от исполнителя — подсказывает нажать «Не могу писать» в канале.
    """
    payload = (command.args or "").strip()
    if payload.startswith("cw_"):
        raw_id = payload[3:]
        if raw_id.isdigit():
            task = await db.get_task(config.db_path, int(raw_id))
            if not task or task["status"] != "published":
                await message.answer(TEXTS["cw_task_closed"])
                return
            is_new, _ = await send_cant_write_notification(
                spamblock_bot=message.bot,
                admin_bot=admin_bot,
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
    if access.allowed:
        await message.answer(TEXTS["spamblock_start_admin"])
    else:
        await message.answer(TEXTS["spamblock_start_user"])
