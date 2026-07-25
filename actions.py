"""Loud — полное управление компьютером + видение экрана (с координатной сеткой)."""

import os, subprocess, webbrowser, datetime, warnings, shutil, base64, json
import urllib.request, urllib.error, tempfile, time, struct
from pathlib import Path

os.environ["HF_HUB_DISABLE_SYMLINKS_WARNING"] = "1"
warnings.filterwarnings("ignore")

# ─── МОНИТОРЫ ────────────────────────────────────────────────────────────────

def get_monitors():
    monitors = []
    try:
        import ctypes, ctypes.wintypes
        user32 = ctypes.windll.user32
        MonitorInfo = []
        def cb(hMonitor, hdcMonitor, lprcMonitor, dwData):
            info = ctypes.create_string_buffer(40)
            struct.pack_into("=i", info, 0, 40)
            user32.GetMonitorInfoW(hMonitor, info)
            cbSize, left, top, right, bottom = struct.unpack_from("=5i", info)
            is_primary = struct.unpack_from("=i", info, 36)[0] == 1
            MonitorInfo.append({"x": left, "y": top, "w": right-left,
                                "h": bottom-top, "primary": is_primary})
            return True
        MONITORENUMPROC = ctypes.WINFUNCTYPE(
            ctypes.c_bool, ctypes.c_ulong, ctypes.c_ulong,
            ctypes.POINTER(ctypes.wintypes.RECT), ctypes.c_double)
        user32.EnumDisplayMonitors(None, None, MONITORENUMPROC(cb), 0)
        monitors = sorted(MonitorInfo, key=lambda m: (not m["primary"], m["x"]))
    except Exception:
        pass
    if not monitors:
        try:
            import pyautogui; w, h = pyautogui.size()
        except: w, h = 1920, 1080
        monitors = [{"x":0,"y":0,"w":w,"h":h,"primary":True}]
    return monitors

_active_monitor_idx = 0

def get_active_monitor():
    monitors = get_monitors()
    idx = min(_active_monitor_idx, len(monitors)-1)
    return monitors[idx], idx

def set_active_monitor(idx: int):
    global _active_monitor_idx
    _active_monitor_idx = idx

def get_monitor_info() -> str:
    monitors = get_monitors()
    return "\n".join(
        f"Монитор {i+1}{' (основной)' if m['primary'] else ''}: {m['w']}×{m['h']}"
        for i, m in enumerate(monitors))

# ─── СКРИНШОТ ────────────────────────────────────────────────────────────────

def take_screenshot_pil(monitor_idx=None):
    from PIL import ImageGrab
    monitors = get_monitors()
    if monitor_idx is None: monitor_idx = _active_monitor_idx
    mon = monitors[min(monitor_idx, len(monitors)-1)]
    bbox = (mon["x"], mon["y"], mon["x"]+mon["w"], mon["y"]+mon["h"])
    try:
        return ImageGrab.grab(bbox=bbox, all_screens=True)
    except TypeError:
        return ImageGrab.grab(bbox=bbox)

def _add_grid(img):
    """
    Накладывает координатную сетку с метками на изображение.
    Доказанный приём для повышения точности локализации объектов
    у vision-моделей (grounding через явные ориентиры).
    """
    from PIL import ImageDraw, ImageFont
    img = img.convert("RGB")
    draw = ImageDraw.Draw(img)
    w, h = img.size
    step = 100  # шаг сетки в пикселях изображения

    try:
        font = ImageFont.truetype("arial.ttf", 13)
    except:
        font = ImageFont.load_default()

    grid_color  = (255, 60, 60)
    label_color = (255, 255, 0)

    for x in range(0, w, step):
        draw.line([(x, 0), (x, h)], fill=grid_color, width=1)
    for y in range(0, h, step):
        draw.line([(0, y), (w, y)], fill=grid_color, width=1)

    for x in range(0, w, step):
        for y in range(0, h, step):
            label = f"{x},{y}"
            # Фон под текстом для читаемости
            tb = draw.textbbox((x+2, y+2), label, font=font)
            draw.rectangle(tb, fill=(0, 0, 0))
            draw.text((x+2, y+2), label, fill=label_color, font=font)

    return img

def screenshot_to_base64_with_grid(monitor_idx=None):
    """
    Скриншот → координатная сетка → base64.
    Возвращает (base64_str, mon_info) для пересчёта координат в реальные.
    """
    from PIL import Image
    import io
    mon, idx = get_active_monitor()
    img = take_screenshot_pil(idx)
    orig_w, orig_h = img.size

    # Уменьшаем перед наложением сетки (сетка остаётся читаемой)
    max_dim = 1400
    scale = min(1.0, max_dim / max(orig_w, orig_h))
    new_w, new_h = int(orig_w*scale), int(orig_h*scale)
    img = img.resize((new_w, new_h), Image.LANCZOS)

    img = _add_grid(img)

    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=85)
    b64 = base64.b64encode(buf.getvalue()).decode()

    return b64, {
        "monitor_x": mon["x"], "monitor_y": mon["y"],
        "orig_w": orig_w, "orig_h": orig_h,
        "img_w": new_w, "img_h": new_h,
        "scale_x": orig_w / new_w, "scale_y": orig_h / new_h,
    }

def vision_to_screen(vx, vy, mon_info):
    real_x = int(vx * mon_info["scale_x"]) + mon_info["monitor_x"]
    real_y = int(vy * mon_info["scale_y"]) + mon_info["monitor_y"]
    return real_x, real_y

# ─── VISION AI ───────────────────────────────────────────────────────────────

VISION_MODELS = [
    "meta-llama/llama-4-maverick-17b-128e-instruct",  # крупнее, точнее
    "meta-llama/llama-4-scout-17b-16e-instruct",      # fallback
]

def ask_screen(instruction: str, api_key: str) -> dict:
    mon, idx = get_active_monitor()
    img_b64, mon_info = screenshot_to_base64_with_grid(idx)

    prompt = f"""Ты управляешь компьютером. Перед тобой скриншот с КРАСНОЙ КООРДИНАТНОЙ СЕТКОЙ.
Жёлтые числа в формате "x,y" на пересечениях линий — это пиксельные координаты ИМЕННО НА ЭТОМ
ИЗОБРАЖЕНИИ (не реального экрана). Используй сетку чтобы максимально точно определить координаты
нужного элемента — посмотри на ближайшие подписи координат и оцени точное положение между ними.

Ответь ТОЛЬКО JSON, без текста до или после:
{{"type":"click","params":{{"x":500,"y":300}}}}
{{"type":"double_click","params":{{"x":500,"y":300}}}}
{{"type":"right_click","params":{{"x":500,"y":300}}}}
{{"type":"type_text","params":{{"text":"текст"}}}}
{{"type":"press_keys","params":{{"keys":"ctrl+c"}}}}
{{"type":"scroll","params":{{"x":500,"y":300,"amount":3}}}}
{{"type":"talk","params":{{"text":"ответ, если кликать не нужно или элемент не найден"}}}}

Инструкция пользователя: {instruction}

Сначала найди глазами нужный элемент, затем посмотри на сетку рядом с ним и вычисли
точные x,y используя видимые подписи координат как ориентир."""

    body = json.dumps({
        "max_tokens": 200,
        "temperature": 0.1,
        "messages": [{
            "role": "user",
            "content": [
                {"type": "text", "text": prompt},
                {"type": "image_url",
                 "image_url": {"url": f"data:image/jpeg;base64,{img_b64}"}}
            ]
        }],
    })

    last_err = None
    for model in VISION_MODELS:
        try:
            payload = json.loads(body)
            payload["model"] = model
            req = urllib.request.Request(
                "https://api.groq.com/openai/v1/chat/completions",
                data=json.dumps(payload).encode(), method="POST",
                headers={"Content-Type":"application/json",
                         "Authorization":f"Bearer {api_key}",
                         "User-Agent":"Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=20) as r:
                data = json.loads(r.read())
                content = data["choices"][0]["message"]["content"].strip()
                start = content.find("{"); end = content.rfind("}")+1
                if start < 0:
                    continue
                action = json.loads(content[start:end])
                if isinstance(action, list): action = action[0]

                if action.get("type") in ("click","double_click","right_click","move_mouse","scroll"):
                    p = action.get("params", {})
                    rx, ry = vision_to_screen(p.get("x",0), p.get("y",0), mon_info)
                    action["params"]["x"] = rx
                    action["params"]["y"] = ry
                return action
        except Exception as e:
            last_err = e
            continue

    return {"type":"talk","params":{"text":f"Vision ошибка: {str(last_err)[:60] if last_err else 'нет ответа'}"}}

# ─── МЫШЬ И КЛАВИАТУРА ───────────────────────────────────────────────────────

def _pg():
    import pyautogui
    pyautogui.FAILSAFE = False
    return pyautogui

def mouse_click(x, y):
    _pg().click(int(x), int(y)); return f"Нажал на ({x}, {y})."

def mouse_double_click(x, y):
    _pg().doubleClick(int(x), int(y)); return f"Двойной клик ({x}, {y})."

def mouse_right_click(x, y):
    _pg().rightClick(int(x), int(y)); return f"Правый клик ({x}, {y})."

def mouse_move(x, y):
    _pg().moveTo(int(x), int(y), duration=0.2); return f"Мышь в ({x}, {y})."

def mouse_scroll(x, y, amount=3):
    _pg().scroll(int(amount), x=int(x), y=int(y)); return "Прокрутил."

def type_text(text: str) -> str:
    try:
        _pg().typewrite(text, interval=0.04); return f"Напечатал: {text[:40]}"
    except Exception as e:
        return f"Ошибка ввода: {e}"

def press_keys(keys: str) -> str:
    try:
        pg = _pg()
        parts = [k.strip() for k in keys.lower().split("+")]
        pg.hotkey(*parts) if len(parts) > 1 else pg.press(parts[0])
        return f"Нажал {keys}."
    except Exception as e:
        return f"Ошибка: {e}"

def _set_monitor(idx: int) -> str:
    set_active_monitor(idx)
    monitors = get_monitors()
    if idx < len(monitors):
        m = monitors[idx]
        return f"Переключился на монитор {idx+1} ({m['w']}×{m['h']})."
    return f"Монитор {idx+1} не найден."

# ─── ПОИСК ПРИЛОЖЕНИЙ ────────────────────────────────────────────────────────

def _find_exe_registry(name):
    try:
        import winreg
        for root in [winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER]:
            for kp in [r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths",
                       r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\App Paths"]:
                try:
                    k=winreg.OpenKey(root,f"{kp}\\{name}.exe")
                    v,_=winreg.QueryValueEx(k,""); winreg.CloseKey(k)
                    if v and Path(v).exists(): return v
                except: pass
    except: pass
    return None

def _find_in_common_paths(name):
    low=name.lower()
    for base in ["C:/Program Files","C:/Program Files (x86)",
                 str(Path.home()/"AppData/Local"),
                 str(Path.home()/"AppData/Roaming"),
                 "D:/Program Files","D:/Games","C:/Games","E:/Games"]:
        bp=Path(base)
        if not bp.exists(): continue
        for folder in bp.iterdir():
            if not folder.is_dir(): continue
            if low in folder.name.lower():
                for exe in folder.glob("*.exe"):
                    if low in exe.stem.lower(): return str(exe)
                exes=list(folder.glob("*.exe"))
                if exes: return str(exes[0])
    return None

def _find_steam_path():
    try:
        import winreg
        for root in [winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER]:
            for kp in [r"SOFTWARE\Valve\Steam",r"SOFTWARE\WOW6432Node\Valve\Steam"]:
                try:
                    k=winreg.OpenKey(root,kp)
                    v,_=winreg.QueryValueEx(k,"InstallPath"); winreg.CloseKey(k)
                    exe=Path(v)/"Steam.exe"
                    if exe.exists(): return str(exe)
                except: pass
    except: pass
    return None

KNOWN = {
    "блокнот":"notepad","notepad":"notepad","калькулятор":"calc","calculator":"calc",
    "проводник":"explorer","explorer":"explorer","paint":"mspaint","пейнт":"mspaint",
    "командная строка":"cmd","терминал":"cmd","cmd":"cmd",
    "диспетчер задач":"taskmgr","task manager":"taskmgr",
    "настройки":"ms-settings:","хром":"chrome","chrome":"chrome","браузер":"chrome",
    "firefox":"firefox","edge":"msedge","опера":"opera","opera":"opera",
    "телеграм":"telegram","telegram":"telegram","дискорд":"discord","discord":"discord",
    "спотифай":"spotify","spotify":"spotify","влц":"vlc","vlc":"vlc",
    "vs code":"code","vscode":"code","код":"code",
    "ворд":"winword","word":"winword","эксель":"excel","excel":"excel",
    "стим":"__steam__","steam":"__steam__","obs":"obs64","обс":"obs64",
}

STEAM_IDS = {
    "дота":"570","dota":"570","dota 2":"570","дота 2":"570",
    "cs2":"730","кс2":"730","cs go":"730","кс го":"730",
    "pubg":"578080","gta 5":"271590","gta v":"271590","гта 5":"271590",
    "cyberpunk":"1091500","киберпанк":"1091500",
    "rust":"252490","раст":"252490","apex":"1172470","апекс":"1172470",
    "terraria":"105600","террария":"105600","rocket league":"252950",
    "l4d2":"550","left 4 dead 2":"550","portal 2":"620","tf2":"440",
}

def open_app(name: str) -> str:
    low=name.lower().strip()
    if low in STEAM_IDS:
        os.system(f"start steam://rungameid/{STEAM_IDS[low]}"); return f"Запускаю {name} через Steam."
    for k,gid in STEAM_IDS.items():
        if k in low or low in k:
            os.system(f"start steam://rungameid/{gid}"); return f"Запускаю {k} через Steam."
    cmd=KNOWN.get(low)
    if cmd=="__steam__":
        s=_find_steam_path()
        if s: subprocess.Popen([s]); return "Открываю Steam."
        os.system("start steam://open/main"); return "Открываю Steam."
    if cmd:
        if cmd=="ms-settings:": os.system("start ms-settings:"); return "Настройки."
        found=shutil.which(cmd) or _find_exe_registry(cmd)
        if found: subprocess.Popen([found]); return f"Открываю {name}."
    found=shutil.which(low) or shutil.which(low+".exe") or _find_exe_registry(low)
    if found: subprocess.Popen([found]); return f"Открываю {name}."
    found=_find_in_common_paths(low)
    if found: subprocess.Popen([found]); return f"Нашёл и открываю {name}."
    r=subprocess.run(f'start "" "{name}"',shell=True,capture_output=True)
    if r.returncode==0: return f"Открываю {name}."
    return f"Не нашёл «{name}». Уточни название."

# ─── ПРОЧИЕ ДЕЙСТВИЯ ─────────────────────────────────────────────────────────

def search_google(q):
    webbrowser.open(f"https://www.google.com/search?q={q.replace(' ','+')}"); return f"Ищу: {q}"

def open_youtube(q=""):
    url=f"https://www.youtube.com/results?search_query={q.replace(' ','+')}" if q else "https://youtube.com"
    webbrowser.open(url); return f"YouTube{': '+q if q else ''}."

def open_url(url):
    if not url.startswith("http"): url="https://"+url
    webbrowser.open(url); return f"Открываю {url}."

def get_time():
    n=datetime.datetime.now(); return f"Сейчас {n.hour} часов {n.minute:02d} минут."

def get_date():
    n=datetime.datetime.now()
    days=["понедельник","вторник","среда","четверг","пятница","суббота","воскресенье"]
    mons=["января","февраля","марта","апреля","мая","июня","июля","августа","сентября","октября","ноября","декабря"]
    return f"{days[n.weekday()]}, {n.day} {mons[n.month-1]} {n.year}."

def screenshot_save():
    ts=datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    path=str(Path.home()/"Desktop"/f"screenshot_{ts}.png")
    img=take_screenshot_pil(); img.save(path); return "Скриншот на рабочем столе."

def volume_set(level):
    level=max(0,min(100,int(level)))
    s=(f"$o=New-Object -ComObject WScript.Shell;"
       f"for($i=0;$i -lt 50;$i++){{$o.SendKeys([char]174)}};"
       f"$n=[math]::Round({level}/2);"
       f"for($i=0;$i -lt $n;$i++){{$o.SendKeys([char]175)}}")
    subprocess.run(["powershell","-command",s],capture_output=True)
    return f"Громкость {level}%."

def volume_up():
    subprocess.run(["powershell","-command",
        "$o=New-Object -ComObject WScript.Shell;for($i=0;$i -lt 5;$i++){$o.SendKeys([char]175)}"],
        capture_output=True); return "Громче."

def volume_down():
    subprocess.run(["powershell","-command",
        "$o=New-Object -ComObject WScript.Shell;for($i=0;$i -lt 5;$i++){$o.SendKeys([char]174)}"],
        capture_output=True); return "Тише."

def volume_mute():
    subprocess.run(["powershell","-command",
        "$o=New-Object -ComObject WScript.Shell;$o.SendKeys([char]173)"],
        capture_output=True); return "Звук выключен."

def run_command(cmd):
    try:
        r=subprocess.run(cmd,shell=True,capture_output=True,text=True,timeout=10)
        out=(r.stdout or r.stderr or "Готово.").strip()[:200]
        return out or "Выполнено."
    except Exception as e: return f"Ошибка: {e}"

def lock_screen():
    subprocess.run(["rundll32.exe","user32.dll,LockWorkStation"]); return "Заблокировано."

def shutdown(delay=60):
    os.system(f"shutdown /s /t {delay}"); return f"Выключение через {delay} секунд."

def cancel_shutdown():
    os.system("shutdown /a"); return "Выключение отменено."

def weather(city=""):
    q=f"погода {city}" if city else "погода сейчас"
    webbrowser.open(f"https://www.google.com/search?q={q.replace(' ','+')}"); return "Открыл погоду."

# ─── ДИСПЕТЧЕР ───────────────────────────────────────────────────────────────

def execute_action(action: dict, api_key: str = "") -> str:
    if isinstance(action, list):
        action = action[0] if action else {}
    if not isinstance(action, dict):
        return "Не понял команду."
    t=action.get("type",""); p=action.get("params",{})
    m={
        "open_app":         lambda: open_app(p.get("name","")),
        "search_google":    lambda: search_google(p.get("query","")),
        "open_youtube":     lambda: open_youtube(p.get("query","")),
        "open_url":         lambda: open_url(p.get("url","")),
        "get_time":         get_time,
        "get_date":         get_date,
        "screenshot":       screenshot_save,
        "volume_set":       lambda: volume_set(p.get("level",50)),
        "volume_up":        volume_up,
        "volume_down":      volume_down,
        "volume_mute":      volume_mute,
        "run_command":      lambda: run_command(p.get("cmd","")),
        "type_text":        lambda: type_text(p.get("text","")),
        "press_keys":       lambda: press_keys(p.get("keys","")),
        "click":            lambda: mouse_click(p.get("x",0),p.get("y",0)),
        "double_click":     lambda: mouse_double_click(p.get("x",0),p.get("y",0)),
        "right_click":      lambda: mouse_right_click(p.get("x",0),p.get("y",0)),
        "move_mouse":       lambda: mouse_move(p.get("x",0),p.get("y",0)),
        "scroll":           lambda: mouse_scroll(p.get("x",0),p.get("y",0),p.get("amount",3)),
        "look_at_screen":   lambda: ask_screen(p.get("instruction","Что на экране?"), api_key) if api_key else "Нет API ключа",
        "set_monitor":      lambda: _set_monitor(int(p.get("index", 0))),
        "open_folder":      lambda: (os.startfile(p.get("path",str(Path.home()))), "Открыл.")[1],
        "shutdown":         lambda: shutdown(int(p.get("delay",60))),
        "cancel_shutdown":  cancel_shutdown,
        "lock_screen":      lock_screen,
        "weather":          lambda: weather(p.get("city","")),
        "talk":             lambda: p.get("text","Слушаю."),
    }
    fn=m.get(t)
    if fn:
        result=fn()
        if isinstance(result, dict):
            return execute_action(result, api_key)
        return result
    return f"Неизвестное действие: {t}"
