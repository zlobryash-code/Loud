"""Loud — Telegram бот. Голосовые и текстовые команды с телефона → выполняются на ПК."""
import os, sys, json, asyncio, logging, tempfile, warnings
from pathlib import Path

os.environ["HF_HUB_DISABLE_SYMLINKS_WARNING"] = "1"
warnings.filterwarnings("ignore")
logging.basicConfig(level=logging.WARNING)

from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import ContextTypes

sys.path.insert(0, str(Path(__file__).parent))
from brain   import ask_loud, load_api_key
from actions import execute_action, take_screenshot_pil
from voice   import transcribe_file

CONFIG_FILE = "config.json"

def load_cfg():
    if Path(CONFIG_FILE).exists():
        with open(CONFIG_FILE, encoding="utf-8") as f:
            return json.load(f)
    return {}

def save_cfg(d):
    c = load_cfg(); c.update(d)
    with open(CONFIG_FILE, "w", encoding="utf-8") as f:
        json.dump(c, f, ensure_ascii=False, indent=2)

def get_allowed_users():
    return load_cfg().get("tg_allowed_users", [])

def is_allowed(update: Update) -> bool:
    allowed = get_allowed_users()
    if not allowed: return True
    return update.effective_user.id in allowed

def main_kb():
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("🖥 Скриншот",     callback_data="screenshot"),
         InlineKeyboardButton("🔊 Громче",       callback_data="vol_up")],
        [InlineKeyboardButton("🔇 Тишина",       callback_data="vol_mute"),
         InlineKeyboardButton("🔉 Тише",         callback_data="vol_down")],
        [InlineKeyboardButton("📋 Помощь",        callback_data="help")],
    ])

async def run_command_sync(text: str, api_key: str, smart: bool = True) -> str:
    try:
        action   = ask_loud(text, api_key, smart=smart)
        response = execute_action(action, api_key)
        return response
    except Exception as e:
        return f"❌ Ошибка: {str(e)[:100]}"

async def cmd_start(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if not is_allowed(update):
        await update.message.reply_text("⛔ Нет доступа."); return
    uid = update.effective_user.id
    cfg = load_cfg()
    users = cfg.get("tg_allowed_users", [])
    if uid not in users:
        users.append(uid); save_cfg({"tg_allowed_users": users})
    name = update.effective_user.first_name or "User"
    await update.message.reply_text(
        f"👋 Привет, {name}!\n\nЯ Loud — твой ИИ на ПК.\n\n"
        f"🎙 Отправь голосовое или напиши команду текстом.\n\n"
        f"Примеры:\n• «Открой браузер»\n• «Найди котиков в Google»\n"
        f"• «Сделай скриншот»\n• «Включи погромче»\n• «Который час»",
        reply_markup=main_kb())

async def cmd_screenshot(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if not is_allowed(update): return
    msg = await update.message.reply_text("📸 Делаю скриншот...")
    try:
        import io
        img = take_screenshot_pil()
        img.thumbnail((1280, 720))
        buf = io.BytesIO(); img.save(buf, format="JPEG", quality=80); buf.seek(0)
        await update.message.reply_photo(buf, caption="🖥 Экран ПК")
        await msg.delete()
    except Exception as e:
        await msg.edit_text(f"❌ {e}")

async def _maybe_screenshot_reply(update, response, prefix=""):
    if "скриншот" in response.lower():
        try:
            import io
            img = take_screenshot_pil()
            img.thumbnail((1280, 720))
            buf = io.BytesIO(); img.save(buf, format="JPEG", quality=80); buf.seek(0)
            await update.message.reply_photo(buf, caption=f"{prefix}✅ {response}")
            return True
        except: pass
    return False

async def handle_text(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if not is_allowed(update): return
    text = update.message.text.strip()
    if not text: return
    api_key = load_api_key()
    if not api_key:
        await update.message.reply_text("❌ API ключ не настроен в Loud."); return

    msg = await update.message.reply_text("⏳ Выполняю...")
    cfg = load_cfg()
    smart = cfg.get("brain_smart", True)
    response = await run_command_sync(text, api_key, smart)

    if await _maybe_screenshot_reply(update, response):
        await msg.delete(); return
    await msg.edit_text(f"✅ {response}", reply_markup=main_kb())

async def handle_voice(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if not is_allowed(update): return
    api_key = load_api_key()
    if not api_key:
        await update.message.reply_text("❌ API ключ не настроен."); return

    msg = await update.message.reply_text("🎙 Распознаю голос...")
    try:
        voice = update.message.voice
        tg_file = await ctx.bot.get_file(voice.file_id)
        tmp = tempfile.NamedTemporaryFile(suffix=".ogg", delete=False)
        await tg_file.download_to_drive(tmp.name)

        wav_path = tmp.name.replace(".ogg", ".wav")
        import subprocess
        subprocess.run(["ffmpeg", "-y", "-i", tmp.name, "-ar", "16000", "-ac", "1", wav_path],
                       capture_output=True)
        Path(tmp.name).unlink(missing_ok=True)

        cfg = load_cfg()
        model_size = cfg.get("model", "medium")
        language   = cfg.get("language", "ru")
        smart      = cfg.get("brain_smart", True)

        await msg.edit_text("🧠 Понимаю команду...")
        text = transcribe_file(wav_path, model_size, language)
        if not text.strip():
            await msg.edit_text("🔇 Не смог распознать голос."); return

        await msg.edit_text(f"🎙 Услышал: «{text}»\n⏳ Выполняю...")
        response = await run_command_sync(text, api_key, smart)

        if await _maybe_screenshot_reply(update, response, prefix=f"🎙 «{text}»\n"):
            await msg.delete(); return

        await msg.edit_text(f"🎙 «{text}»\n✅ {response}", reply_markup=main_kb())
    except Exception as e:
        await msg.edit_text(f"❌ Ошибка: {str(e)[:120]}")

async def handle_callback(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    api_key = load_api_key()

    if q.data == "screenshot":
        try:
            import io
            img = take_screenshot_pil()
            img.thumbnail((1280, 720))
            buf = io.BytesIO(); img.save(buf, format="JPEG", quality=80); buf.seek(0)
            await q.message.reply_photo(buf, caption="🖥 Экран ПК")
        except Exception as e:
            await q.message.reply_text(f"❌ {e}")
        return

    if q.data == "help":
        await q.message.reply_text(
            "📋 Что я умею:\n\n"
            "🎙 Голосом или текстом:\n"
            "• Открой приложение\n• Найди что-то в Google\n"
            "• Сделай скриншот\n• Громкость на 50\n"
            "• Который час\n• Нажми Win+D\n• Напечатай текст\n"
            "• Выбери героя в игре (вижу экран)\n• Открой сайт\n"
            "• Выключи компьютер через 5 минут",
            reply_markup=main_kb())
        return

    quick = {"vol_up": "volume_up", "vol_down": "volume_down", "vol_mute": "volume_mute"}
    if q.data in quick:
        try:
            resp = execute_action({"type": quick[q.data]}, api_key)
            await q.message.reply_text(f"✅ {resp}", reply_markup=main_kb())
        except Exception as e:
            await q.message.reply_text(f"❌ {e}")
