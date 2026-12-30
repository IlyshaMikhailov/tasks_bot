import asyncio
import logging
import sys
from contextlib import suppress

from aiogram import Bot, Dispatcher, F, Router
from aiogram.client.default import DefaultBotProperties
from aiogram.client.session.aiohttp import AiohttpSession
from aiogram.enums import ChatType, ParseMode
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import BotCommand, BotCommandScopeChat, Message

from config import Config, load_config
from database import init_db
from handlers import common_router, owner_router, spamblock_router, tasks_router
from scheduler import scheduler_loop
from services import TaskRateLimiter, access_denied_text, check_user_access

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    handlers=[logging.StreamHandler(sys.stdout)],
)
logger = logging.getLogger("tasks_bot")

fallback_router = Router(name="fallback")


@fallback_router.message(F.chat.type == ChatType.PRIVATE)
async def fallback_private_message(message: Message, config: Config) -> None:
    access = await check_user_access(config, message.from_user)
    if not access.allowed:
        await message.answer(access_denied_text(config, access))
        return
    await message.answer("ℹ️ Используйте кнопки меню или команду /start.")


async def main() -> None:
    try:
        config = load_config()
    except Exception as exc:
        logger.critical("Ошибка конфигурации: %s", exc)
        return

    await init_db(
        config.db_path,
        default_channel_id=config.default_channel_id,
        default_post_interval=config.post_interval_minutes,
        default_auto_close=config.auto_close_minutes,
    )

    session: AiohttpSession | None = None
    if config.proxy_url:
        logger.info("Используется прокси: %s", config.proxy_url)
        session = AiohttpSession(proxy=config.proxy_url)

    bot = Bot(
        token=config.bot_token,
        session=session,
        default=DefaultBotProperties(parse_mode=ParseMode.HTML),
    )

    spamblock_bot: Bot | None = None
    if config.spamblock_bot_token:
        sb_session = AiohttpSession(proxy=config.proxy_url) if config.proxy_url else None
        spamblock_bot = Bot(
            token=config.spamblock_bot_token,
            session=sb_session,
            default=DefaultBotProperties(parse_mode=ParseMode.HTML),
        )

    bot_username: str | None = None
    scheduler_task: asyncio.Task | None = None
    spamblock_polling_task: asyncio.Task | None = None
    try:
        try:
            me = await bot.get_me()
            bot_username = me.username
            logger.info("Авторизован админ-бот @%s (id=%s)", bot_username, me.id)
        except Exception as exc:
            logger.warning("Не удалось получить данные get_me(): %s", exc)

        if spamblock_bot is not None:
            try:
                sb_me = await spamblock_bot.get_me()
                logger.info("Авторизован спамблок-бот @%s (id=%s)", sb_me.username, sb_me.id)
                await spamblock_bot.set_my_commands(
                    [BotCommand(command="start", description="Подключить уведомления")]
                )
                await spamblock_bot.delete_webhook(drop_pending_updates=True)
            except Exception as exc:
                logger.warning("Ошибка инициализации спамблок-бота: %s", exc)

        dp = Dispatcher(storage=MemoryStorage())
        dp["config"] = config
        dp["bot_username"] = bot_username
        dp["spamblock_bot"] = spamblock_bot
        dp["rate_limiter"] = TaskRateLimiter(max_per_minute=config.max_tasks_per_minute)

        dp.include_router(common_router)
        dp.include_router(owner_router)
        dp.include_router(tasks_router)
        dp.include_router(fallback_router)

        if spamblock_bot is not None:
            sb_dp = Dispatcher(storage=MemoryStorage())
            sb_dp["config"] = config
            sb_dp["admin_bot"] = bot
            sb_dp.include_router(spamblock_router)
            spamblock_polling_task = asyncio.create_task(
                sb_dp.start_polling(
                    spamblock_bot,
                    allowed_updates=["message"],
                    handle_signals=False,
                ),
                name="spamblock_bot_polling",
            )

        try:
            await bot.set_my_commands(
                [
                    BotCommand(command="start", description="Главное меню"),
                    BotCommand(command="cancel", description="Отменить действие"),
                ]
            )
        except Exception as exc:
            logger.warning("Не удалось зарегистрировать общие команды: %s", exc)

        for owner_id in config.owner_ids:
            try:
                await bot.set_my_commands(
                    [
                        BotCommand(command="start", description="Панель владельца"),
                        BotCommand(command="admins", description="Список администрации"),
                        BotCommand(command="add_admin", description="Добавить админа"),
                        BotCommand(command="remove_admin", description="Снять админа"),
                        BotCommand(command="set_channel", description="Задать канал"),
                        BotCommand(command="platforms", description="Управление платформами"),
                        BotCommand(command="logs", description="Логи и статистика"),
                        BotCommand(command="cancel", description="Отменить действие"),
                    ],
                    scope=BotCommandScopeChat(chat_id=owner_id),
                )
            except Exception:
                pass

        await bot.delete_webhook(drop_pending_updates=True)

        scheduler_task = asyncio.create_task(
            scheduler_loop(bot, config, bot_username),
            name="tasks_bot_scheduler",
        )

        logger.info(
            "Бот публикации заданий запущен (OWNER_IDS=%s, DEFAULT_CHANNEL_ID=%s, SPAMBLOCK_BOT=@%s)",
            config.owner_ids,
            config.default_channel_id,
            config.spamblock_bot_username if spamblock_bot else "disabled",
        )

        await dp.start_polling(
            bot,
            allowed_updates=["message", "callback_query"],
        )
    finally:
        if scheduler_task is not None:
            scheduler_task.cancel()
            with suppress(asyncio.CancelledError):
                await scheduler_task
        if spamblock_polling_task is not None:
            spamblock_polling_task.cancel()
            with suppress(asyncio.CancelledError):
                await spamblock_polling_task
        await bot.session.close()
        if spamblock_bot is not None:
            await spamblock_bot.session.close()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except (KeyboardInterrupt, SystemExit):
        logger.info("Бот публикации заданий остановлен.")
