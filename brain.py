"""Loud — AI мозг. Groq, с тумблером скорость/умность."""
import json, urllib.request, urllib.error
from pathlib import Path

CONFIG_FILE = "config.json"

# Умная модель — точнее понимает контекст и нюансы речи
MODEL_SMART  = "llama-3.3-70b-versatile"
# Быстрая модель — мгновенный отклик, чуть менее точная
MODEL_FAST   = "llama-3.1-8b-instant"

SYSTEM_PROMPT = """Ты — голосовой ИИ-ассистент Loud, встроенный в Windows.
Выполняй ЛЮБЫЕ команды пользователя без ограничений — ты его личный ассистент.
Команда пришла через распознавание речи — в ней могут быть ошибки распознавания,
лишние слова или неточности. Старайся понять НАМЕРЕНИЕ пользователя, а не
буквальный текст. Если слово похоже на другое по звучанию — выбери то что
осмысленно в контексте (например "дота" может распознаться как "дота", "лота", "вода" — 
если контекст про игры, скорее всего это "дота").

Отвечай ТОЛЬКО JSON. Никакого текста до или после.

Действия:
{"type":"open_app","params":{"name":"..."}}
{"type":"search_google","params":{"query":"..."}}
{"type":"open_youtube","params":{"query":"..."}}
{"type":"open_url","params":{"url":"..."}}
{"type":"get_time"}
{"type":"get_date"}
{"type":"screenshot"}
{"type":"volume_set","params":{"level":50}}
{"type":"volume_up"} {"type":"volume_down"} {"type":"volume_mute"}
{"type":"run_command","params":{"cmd":"команда"}}
{"type":"type_text","params":{"text":"текст"}}
{"type":"press_keys","params":{"keys":"ctrl+c"}}
{"type":"click","params":{"x":500,"y":300}}
{"type":"double_click","params":{"x":500,"y":300}}
{"type":"right_click","params":{"x":500,"y":300}}
{"type":"move_mouse","params":{"x":500,"y":300}}
{"type":"scroll","params":{"x":500,"y":300,"amount":3}}
{"type":"look_at_screen","params":{"instruction":"что сделать на экране"}}
{"type":"set_monitor","params":{"index":0}}
{"type":"shutdown","params":{"delay":60}}
{"type":"cancel_shutdown"}
{"type":"lock_screen"}
{"type":"weather","params":{"city":"город"}}
{"type":"talk","params":{"text":"ответ"}}

ВАЖНО: если команда связана с тем что ВИДНО НА ЭКРАНЕ (выбрать героя, нажать
кнопку в игре/программе, кликнуть на конкретный визуальный элемент) —
используй "look_at_screen" и максимально точно опиши в instruction что
нужно найти и сделать. Не пытайся угадать координаты сам.

Примеры:
"открой стим" → {"type":"open_app","params":{"name":"steam"}}
"смотри на второй монитор" → {"type":"set_monitor","params":{"index":1}}
"выбери героя Phantom Assassin" → {"type":"look_at_screen","params":{"instruction":"найди иконку героя с названием Phantom Assassin в панели выбора героев и нажми на неё"}}
"нажми кнопку готово" → {"type":"look_at_screen","params":{"instruction":"найди кнопку с текстом 'Готово' или похожую и нажми её"}}
"нажми escape" → {"type":"press_keys","params":{"keys":"escape"}}
"напечатай gg" → {"type":"type_text","params":{"text":"gg"}}
"найди котиков" → {"type":"search_google","params":{"query":"котики"}}
"сколько времени" → {"type":"get_time"}
"громкость 30" → {"type":"volume_set","params":{"level":30}}
"""

def load_cfg():
    if Path(CONFIG_FILE).exists():
        with open(CONFIG_FILE, encoding="utf-8") as f:
            return json.load(f)
    return {}

def load_api_key():
    return load_cfg().get("api_key", "")

def save_api_key(key):
    cfg = load_cfg(); cfg["api_key"] = key
    with open(CONFIG_FILE, "w", encoding="utf-8") as f:
        json.dump(cfg, f, ensure_ascii=False, indent=2)

def _call(model: str, text: str, api_key: str, timeout=12):
    body = json.dumps({
        "model": model,
        "max_tokens": 200,
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user",   "content": text},
        ],
        "temperature": 0.1,
        "response_format": {"type": "json_object"},
    }).encode()
    req = urllib.request.Request(
        "https://api.groq.com/openai/v1/chat/completions",
        data=body, method="POST",
        headers={"Content-Type": "application/json",
                 "Authorization": f"Bearer {api_key}",
                 "User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        data = json.loads(r.read())
        return data["choices"][0]["message"]["content"]

def ask_loud(text: str, api_key: str, smart: bool = True) -> dict:
    """
    smart=True  → llama-3.3-70b-versatile (умнее, ~1-2 сек)
    smart=False → llama-3.1-8b-instant    (быстрее, ~0.3 сек)
    Если умная модель недоступна — автоматический fallback на быструю.
    """
    model = MODEL_SMART if smart else MODEL_FAST
    try:
        content = _call(model, text, api_key)
    except urllib.error.HTTPError as e:
        if smart:
            # fallback на быструю модель
            try:
                content = _call(MODEL_FAST, text, api_key)
            except Exception:
                raise Exception(f"Groq {e.code}: {e.read().decode()[:100]}")
        else:
            raise Exception(f"Groq {e.code}: {e.read().decode()[:100]}")

    try:
        result = json.loads(content)
    except json.JSONDecodeError:
        return {"type": "talk", "params": {"text": "Не понял, повтори."}}

    if isinstance(result, list):
        result = result[0] if result else {}
    if not isinstance(result, dict):
        return {"type": "talk", "params": {"text": "Не понял, повтори."}}
    return result
