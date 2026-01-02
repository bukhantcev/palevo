
import asyncio
import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Dict

from aiogram import Bot, Dispatcher, Router, F
from aiogram.enums import ContentType
from aiogram.filters import Command
from aiogram.types import (
    BotCommandScopeAllPrivateChats,
    FSInputFile,
    Message,
    ReplyKeyboardMarkup,
    KeyboardButton,
)

from dotenv import load_dotenv

# Pillow is used to generate the channel avatar image
from PIL import Image


@dataclass(frozen=True)
class Config:
    bot_token: str
    channel_id: str  # can be numeric (-100...) or @username
    user1_id: int
    user2_id: int
    state_file: Path
    avatar_file: Path


def load_config() -> Config:
    load_dotenv()

    bot_token = os.getenv("BOT_TOKEN", "").strip()
    channel_id = os.getenv("CHANNEL_ID", "").strip()
    user1_id = int(os.getenv("USER1_ID", "0"))
    user2_id = int(os.getenv("USER2_ID", "0"))

    state_file = Path(os.getenv("STATE_FILE", "state.json")).resolve()
    avatar_file = Path(os.getenv("AVATAR_FILE", "avatar.png")).resolve()

    if not bot_token:
        raise RuntimeError("BOT_TOKEN is required")
    if not channel_id:
        raise RuntimeError("CHANNEL_ID is required")
    if user1_id <= 0 or user2_id <= 0:
        raise RuntimeError("USER1_ID and USER2_ID must be positive integers")

    return Config(
        bot_token=bot_token,
        channel_id=channel_id,
        user1_id=user1_id,
        user2_id=user2_id,
        state_file=state_file,
        avatar_file=avatar_file,
    )


def _default_state(cfg: Config) -> Dict[str, bool]:
    return {str(cfg.user1_id): False, str(cfg.user2_id): False}


def load_state(cfg: Config) -> Dict[str, bool]:
    if not cfg.state_file.exists():
        state = _default_state(cfg)
        save_state(cfg, state)
        return state

    try:
        data = json.loads(cfg.state_file.read_text(encoding="utf-8"))
        state = _default_state(cfg)
        if isinstance(data, dict):
            for k in state.keys():
                if k in data:
                    state[k] = bool(data[k])
        return state
    except Exception:
        state = _default_state(cfg)
        save_state(cfg, state)
        return state


def save_state(cfg: Config, state: Dict[str, bool]) -> None:
    cfg.state_file.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")


def build_avatar(cfg: Config, state: Dict[str, bool]) -> Path:
    """Creates 512x512 PNG:
    - both true: all green
    - both false: all red
    - one true, one false: half/half, with left half = user1, right half = user2
    """
    u1 = state.get(str(cfg.user1_id), False)
    u2 = state.get(str(cfg.user2_id), False)

    green = (0, 200, 0)
    red = (220, 0, 0)

    if u1 and u2:
        img = Image.new("RGB", (512, 512), green)
    elif (not u1) and (not u2):
        img = Image.new("RGB", (512, 512), red)
    else:
        left = green if u1 else red
        right = green if u2 else red
        img = Image.new("RGB", (512, 512), red)
        img.paste(Image.new("RGB", (256, 512), left), (0, 0))
        img.paste(Image.new("RGB", (256, 512), right), (256, 0))

    cfg.avatar_file.parent.mkdir(parents=True, exist_ok=True)
    img.save(cfg.avatar_file, format="PNG", optimize=True)
    return cfg.avatar_file


def status_text(cfg: Config, state: Dict[str, bool]) -> str:
    u1 = "✅" if state.get(str(cfg.user1_id), False) else "❌"
    u2 = "✅" if state.get(str(cfg.user2_id), False) else "❌"
    return (
        "Статус участия:\n"
        f"USER1 ({cfg.user1_id}): {u1}\n"
        f"USER2 ({cfg.user2_id}): {u2}\n"
        "\nУправление кнопками ниже"
    )


def is_allowed_user(cfg: Config, user_id: int) -> bool:
    return user_id in (cfg.user1_id, cfg.user2_id)


def main_keyboard() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text="📨 Отправить запрос")],
            [KeyboardButton(text="✅ Участвую"), KeyboardButton(text="❌ Не участвую")],
        ],
        resize_keyboard=True,
        one_time_keyboard=False,
        selective=True,
    )


router = Router()


@router.message(
    F.content_type.in_({
        ContentType.NEW_CHAT_MEMBERS,
        ContentType.LEFT_CHAT_MEMBER,
        ContentType.NEW_CHAT_TITLE,
        ContentType.NEW_CHAT_PHOTO,
        ContentType.DELETE_CHAT_PHOTO,
        ContentType.PINNED_MESSAGE,
        ContentType.GROUP_CHAT_CREATED,
        ContentType.SUPERGROUP_CHAT_CREATED,
        ContentType.CHANNEL_CHAT_CREATED,
        ContentType.MIGRATE_TO_CHAT_ID,
        ContentType.MIGRATE_FROM_CHAT_ID,
    })
)
async def delete_service_messages(message: Message) -> None:
    try:
        await message.delete()
    except Exception:
        pass


@router.channel_post(
    F.content_type.in_({
        ContentType.NEW_CHAT_MEMBERS,
        ContentType.LEFT_CHAT_MEMBER,
        ContentType.NEW_CHAT_TITLE,
        ContentType.NEW_CHAT_PHOTO,
        ContentType.DELETE_CHAT_PHOTO,
        ContentType.PINNED_MESSAGE,
        ContentType.GROUP_CHAT_CREATED,
        ContentType.SUPERGROUP_CHAT_CREATED,
        ContentType.CHANNEL_CHAT_CREATED,
        ContentType.MIGRATE_TO_CHAT_ID,
        ContentType.MIGRATE_FROM_CHAT_ID,
    })
)
async def delete_service_channel_posts(message: Message) -> None:
    try:
        await message.delete()
    except Exception:
        pass


@router.message(F.text.contains("фотография канала обновлена"))
async def delete_photo_updated_text(message: Message) -> None:
    try:
        await message.delete()
    except Exception:
        pass


@router.channel_post(F.text.contains("фотография канала обновлена"))
async def delete_photo_updated_text_channel_post(message: Message) -> None:
    try:
        await message.delete()
    except Exception:
        pass


@router.message(Command("start"))
async def cmd_start(message: Message, bot: Bot, cfg: Config) -> None:
    if message.chat.type != "private":
        return
    if not is_allowed_user(cfg, message.from_user.id):
        return

    state = load_state(cfg)
    await message.answer(status_text(cfg, state), reply_markup=main_keyboard())


@router.message(Command("status"))
async def cmd_status(message: Message, bot: Bot, cfg: Config) -> None:
    if message.chat.type != "private":
        return
    if not is_allowed_user(cfg, message.from_user.id):
        return

    state = load_state(cfg)
    await message.answer(status_text(cfg, state), reply_markup=main_keyboard())


async def _apply_state_and_update_photo(bot: Bot, cfg: Config, state: Dict[str, bool]) -> None:
    save_state(cfg, state)
    avatar_path = build_avatar(cfg, state)

    await bot.set_chat_photo(
        chat_id=cfg.channel_id,
        photo=FSInputFile(str(avatar_path)),
    )


@router.message(F.text == "📨 Отправить запрос")
async def txt_send_request(message: Message, bot: Bot, cfg: Config) -> None:
    if message.chat.type != "private":
        return
    if not is_allowed_user(cfg, message.from_user.id):
        return

    # Отправил запрос => участвует (его сторона зеленеет)
    state = load_state(cfg)
    state[str(message.from_user.id)] = True
    await _apply_state_and_update_photo(bot, cfg, state)

    await bot.send_message(chat_id=cfg.channel_id, text="На канале Lasertech новый семинар! Подтвердить свое участие можно через нашего бота @chtotos_bot")
    await message.answer("Запрос отправлен", reply_markup=main_keyboard())


@router.message(F.text == "✅ Участвую")
async def txt_participate(message: Message, bot: Bot, cfg: Config) -> None:
    if message.chat.type != "private":
        return
    if not is_allowed_user(cfg, message.from_user.id):
        return

    state = load_state(cfg)
    state[str(message.from_user.id)] = True
    await _apply_state_and_update_photo(bot, cfg, state)
    await message.answer("Ок: участвуешь ✅", reply_markup=main_keyboard())


@router.message(F.text == "❌ Не участвую")
async def txt_not_participate(message: Message, bot: Bot, cfg: Config) -> None:
    if message.chat.type != "private":
        return
    if not is_allowed_user(cfg, message.from_user.id):
        return

    state = load_state(cfg)
    state[str(message.from_user.id)] = False
    await _apply_state_and_update_photo(bot, cfg, state)
    await message.answer("Ок: не участвуешь ❌", reply_markup=main_keyboard())


async def set_commands(bot: Bot) -> None:
    # Remove bot menu commands
    await bot.set_my_commands([])
    await bot.set_my_commands([], scope=BotCommandScopeAllPrivateChats())
    from aiogram.types import BotCommandScopeAllGroupChats

    await bot.set_my_commands([], scope=BotCommandScopeAllGroupChats())


async def main() -> None:
    cfg = load_config()

    bot = Bot(token=cfg.bot_token)
    dp = Dispatcher()
    dp["cfg"] = cfg
    dp.include_router(router)

    await set_commands(bot)

    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())