"""Loud — глобальный перехват правого Alt. Пробует ctypes → keyboard → pynput."""
import threading, time, ctypes

VK_RMENU = 0xA5   # правый Alt

def _try_ctypes(on_press, on_release):
    user32 = ctypes.windll.user32
    state  = [False]
    def check():
        while True:
            down = bool(user32.GetAsyncKeyState(VK_RMENU) & 0x8000)
            if down and not state[0]:
                state[0] = True; on_press()
            elif not down and state[0]:
                state[0] = False; on_release()
            time.sleep(0.02)
    threading.Thread(target=check, daemon=True).start()
    return True

def _try_keyboard(on_press, on_release):
    import keyboard
    state = [False]
    def check():
        while True:
            down = keyboard.is_pressed("right alt")
            if down and not state[0]:
                state[0] = True; on_press()
            elif not down and state[0]:
                state[0] = False; on_release()
            time.sleep(0.02)
    threading.Thread(target=check, daemon=True).start()
    return True

def _try_pynput(on_press, on_release):
    from pynput import keyboard as kb
    def _press(key):
        if key == kb.Key.alt_r: on_press()
    def _release(key):
        if key == kb.Key.alt_r: on_release()
    lst = kb.Listener(on_press=_press, on_release=_release)
    lst.daemon = True; lst.start()
    return True

def start_hotkey(on_press, on_release, status_cb=None):
    for name, fn in [("ctypes/Win32", _try_ctypes),
                     ("keyboard",     _try_keyboard),
                     ("pynput",       _try_pynput)]:
        try:
            fn(on_press, on_release)
            if status_cb: status_cb(f"✅ Hotkey: {name}")
            return name
        except Exception:
            continue
    if status_cb: status_cb("❌ Hotkey не работает — используй пробел")
    return None
