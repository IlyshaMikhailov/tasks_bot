import os
import re
from dataclasses import dataclass
from datetime import timedelta, timezone, tzinfo
from pathlib import Path
from zoneinfo import ZoneInfo

from dotenv import load_dotenv

_FALLBACK_TZ_OFFSETS: dict[str, int] = {
    "UTC": 0,
    "Europe/Kaliningrad": 2,
    "Europe/Moscow": 3,
    "Europe/Minsk": 3,
    "Europe/Samara": 4,
    "Asia/Yekaterinburg": 5,
    "Asia/Omsk": 6,
    "Asia/Novosibirsk": 7,
    "Asia/Krasnoyarsk": 7,
    "Asia/Irkutsk": 8,
    "Asia/Yakutsk": 9,
    "Asia/Vladivostok": 10,
    "Asia/Magadan": 11,
    "Asia/Kamchatka": 12,
}
_UTC_OFFSET_RE = re.compile(r"^UTC([+-])(\d{1,2})(?::?(\d{2}))?$", re.IGNORECASE)

BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env")

DEFAULT_OWNER_ID = 7040194718
DEFAULT_TIMEZONE = "Europe/Moscow"
DEFAULT_POST_INTERVAL_MINUTES = 20
DEFAULT_AUTO_CLOSE_MINUTES = 90
DEFAULT_ADMIN_DAYS = 7
DEFAULT_MAX_EXTEND_DAYS = 3650
DEFAULT_MAX_DESCRIPTION_LEN = 2000
DEFAULT_MAX_TASKS_PER_MINUTE = 5
DEFAULT_SCHEDULER_TICK_SECONDS = 25

DEFAULT_HOW_TO_TAKE_URL = "https://telegra.ph/Informaciya-o-rabote-12-02"
DEFAULT_PAYMENTS_URL = "https://t.me/payment_aqua"
DEFAULT_SUPPORT_URL = "https://t.me/helpers_aqua_bot"
DEFAULT_ACCESS_CONTACT = "@KennedyGarant"
DEFAULT_SPAMBLOCK_BOT_USERNAME = "aqua_spamblock_bot"


@dataclass(frozen=True)
class Config:
    bot_token: str
    owner_ids: tuple[int, ...]
    spamblock_bot_token: str | None = None
    spamblock_bot_username: str = DEFAULT_SPAMBLOCK_BOT_USERNAME
    default_channel_id: str | None = None
    db_path: str = str(BASE_DIR / "tasks_bot.db")
    proxy_url: str | None = None
    timezone_name: str = DEFAULT_TIMEZONE
    post_interval_minutes: int = DEFAULT_POST_INTERVAL_MINUTES
    auto_close_minutes: int = DEFAULT_AUTO_CLOSE_MINUTES
    default_admin_days: int = DEFAULT_ADMIN_DAYS
    max_extend_days: int = DEFAULT_MAX_EXTEND_DAYS
    max_description_len: int = DEFAULT_MAX_DESCRIPTION_LEN
    max_tasks_per_minute: int = DEFAULT_MAX_TASKS_PER_MINUTE
    scheduler_tick_seconds: int = DEFAULT_SCHEDULER_TICK_SECONDS
    how_to_take_url: str = DEFAULT_HOW_TO_TAKE_URL
    payments_url: str = DEFAULT_PAYMENTS_URL
    support_url: str = DEFAULT_SUPPORT_URL
    access_contact: str = DEFAULT_ACCESS_CONTACT

    @property
    def primary_owner_id(self) -> int:
        return self.owner_ids[0]

    @property
    def tz(self) -> tzinfo:
        try:
            return ZoneInfo(self.timezone_name)
        except Exception:
            if self.timezone_name in _FALLBACK_TZ_OFFSETS:
                hours = _FALLBACK_TZ_OFFSETS[self.timezone_name]
                return timezone(timedelta(hours=hours), name=self.timezone_name)
            m = _UTC_OFFSET_RE.match(self.timezone_name.strip())
            if m:
                sign = 1 if m.group(1) == "+" else -1
                hrs = int(m.group(2))
                mins = int(m.group(3) or 0)
                return timezone(sign * timedelta(hours=hrs, minutes=mins), name=self.timezone_name)
            return timezone(timedelta(hours=3), name="Europe/Moscow")

    def is_owner(self, user_id: int | None) -> bool:
        return user_id is not None and user_id in self.owner_ids


def _parse_int_env(name: str, default: int, min_value: int = 1) -> int:
    raw = os.getenv(name, "").strip()
    if not raw:
        return default
    try:
        val = int(raw)
        if val < min_value:
            raise ValueError
        return val
    except ValueError:
        raise ValueError(f"Некорректное значение {name}='{raw}' (ожидается целое >= {min_value})")


def load_config() -> Config:
    bot_token = os.getenv("BOT_TOKEN", "").strip()
    spamblock_bot_token = os.getenv("SPAMBLOCK_BOT_TOKEN", "").strip() or None
    spamblock_bot_username = (
        os.getenv("SPAMBLOCK_BOT_USERNAME", DEFAULT_SPAMBLOCK_BOT_USERNAME).strip().lstrip("@")
        or DEFAULT_SPAMBLOCK_BOT_USERNAME
    )
    owner_raw = os.getenv("OWNER_ID", "").strip()
    default_channel_id = os.getenv("DEFAULT_CHANNEL_ID", "").strip() or None
    db_path_raw = os.getenv("DB_PATH", "tasks_bot.db").strip() or "tasks_bot.db"
    proxy_url = os.getenv("PROXY_URL", "").strip() or None
    timezone_name = os.getenv("TIMEZONE", DEFAULT_TIMEZONE).strip() or DEFAULT_TIMEZONE
    how_to_take_url = os.getenv("HOW_TO_TAKE_URL", DEFAULT_HOW_TO_TAKE_URL).strip() or DEFAULT_HOW_TO_TAKE_URL
    payments_url = os.getenv("PAYMENTS_URL", DEFAULT_PAYMENTS_URL).strip() or DEFAULT_PAYMENTS_URL
    support_url = os.getenv("SUPPORT_URL", DEFAULT_SUPPORT_URL).strip() or DEFAULT_SUPPORT_URL
    access_contact = os.getenv("ACCESS_CONTACT", DEFAULT_ACCESS_CONTACT).strip() or DEFAULT_ACCESS_CONTACT

    errors: list[str] = []
    if not bot_token or bot_token == "YOUR_BOT_TOKEN_HERE":
        errors.append("BOT_TOKEN не задан в .env")

    owner_ids: list[int] = []
    if not owner_raw:
        errors.append("OWNER_ID не задан в .env")
    else:
        for part in owner_raw.split(","):
            p = part.strip()
            if not p:
                continue
            try:
                owner_ids.append(int(p))
            except ValueError:
                errors.append(f"Некорректный ID в OWNER_ID: '{p}'")
        if not owner_ids:
            errors.append("OWNER_ID не содержит корректных числовых ID")

    try:
        post_interval_minutes = _parse_int_env("POST_INTERVAL_MINUTES", DEFAULT_POST_INTERVAL_MINUTES, min_value=0)
        auto_close_minutes = _parse_int_env("AUTO_CLOSE_MINUTES", DEFAULT_AUTO_CLOSE_MINUTES, min_value=1)
        default_admin_days = _parse_int_env("DEFAULT_ADMIN_DAYS", DEFAULT_ADMIN_DAYS, min_value=1)
        max_extend_days = _parse_int_env("MAX_EXTEND_DAYS", DEFAULT_MAX_EXTEND_DAYS, min_value=1)
        max_description_len = _parse_int_env("MAX_DESCRIPTION_LEN", DEFAULT_MAX_DESCRIPTION_LEN, min_value=100)
        max_tasks_per_minute = _parse_int_env("MAX_TASKS_PER_MINUTE", DEFAULT_MAX_TASKS_PER_MINUTE, min_value=1)
        scheduler_tick_seconds = _parse_int_env("SCHEDULER_TICK_SECONDS", DEFAULT_SCHEDULER_TICK_SECONDS, min_value=5)
    except ValueError as exc:
        errors.append(str(exc))
        post_interval_minutes = DEFAULT_POST_INTERVAL_MINUTES
        auto_close_minutes = DEFAULT_AUTO_CLOSE_MINUTES
        default_admin_days = DEFAULT_ADMIN_DAYS
        max_extend_days = DEFAULT_MAX_EXTEND_DAYS
        max_description_len = DEFAULT_MAX_DESCRIPTION_LEN
        max_tasks_per_minute = DEFAULT_MAX_TASKS_PER_MINUTE
        scheduler_tick_seconds = DEFAULT_SCHEDULER_TICK_SECONDS

    if errors:
        raise ValueError("Ошибки конфигурации .env:\n" + "\n".join(f"- {e}" for e in errors))

    db_path_obj = Path(db_path_raw)
    if not db_path_obj.is_absolute():
        db_path_obj = BASE_DIR / db_path_obj

    return Config(
        bot_token=bot_token,
        owner_ids=tuple(dict.fromkeys(owner_ids)),
        spamblock_bot_token=spamblock_bot_token,
        spamblock_bot_username=spamblock_bot_username,
        default_channel_id=default_channel_id,
        db_path=str(db_path_obj),
        proxy_url=proxy_url,
        timezone_name=timezone_name,
        post_interval_minutes=post_interval_minutes,
        auto_close_minutes=auto_close_minutes,
        default_admin_days=default_admin_days,
        max_extend_days=max_extend_days,
        max_description_len=max_description_len,
        max_tasks_per_minute=max_tasks_per_minute,
        scheduler_tick_seconds=scheduler_tick_seconds,
        how_to_take_url=how_to_take_url,
        payments_url=payments_url,
        support_url=support_url,
        access_contact=access_contact,
    )
