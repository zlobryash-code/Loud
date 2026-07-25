import os, warnings
os.environ["HF_HUB_DISABLE_SYMLINKS_WARNING"] = "1"
warnings.filterwarnings("ignore")

import tkinter as tk
import customtkinter as ctk
import threading, json, math, time, numpy as np, sounddevice as sd
from pathlib import Path

from hotkey  import start_hotkey
from brain   import ask_loud, load_api_key, save_api_key
from actions import (execute_action, ask_screen, take_screenshot_pil,
                     get_monitors, set_active_monitor)
from voice   import Recorder, transcribe_file, speak_async, list_microphones, test_microphone

CONFIG_FILE = "config.json"
TRANSPARENT = "#010101"

def load_cfg():
    try:
        if Path(CONFIG_FILE).exists():
            with open(CONFIG_FILE,encoding="utf-8") as f: return json.load(f)
    except: pass
    return {}

def save_cfg(d):
    c=load_cfg(); c.update(d)
    with open(CONFIG_FILE,"w",encoding="utf-8") as f:
        json.dump(c,f,ensure_ascii=False,indent=2)

class S:
    IDLE="idle";LISTENING="listening";THINKING="thinking";SPEAKING="speaking"

# ─── ОРБ ─────────────────────────────────────────────────────────────────────

class Orb(tk.Canvas):
    R=62
    def __init__(self,parent,size=165,**kw):
        super().__init__(parent,width=size,height=size,
                         bg="#0a0a1a",highlightthickness=0,**kw)
        self.state=S.IDLE; self._ph=0.0
        self._cx=size//2; self._cy=size//2
        self._alive=True; self._tick()

    def _tick(self):
        if not self._alive: return
        self._ph+=0.055; self._draw(); self.after(28,self._tick)

    def _draw(self):
        self.delete("all")
        cx,cy,ph,st=self._cx,self._cy,self._ph,self.state
        pulse=math.sin(ph*(1.6 if st==S.SPEAKING else 0.55))*7
        ring_cfg={
            S.IDLE:     (1,"#6c63ff",0.13,0.45),
            S.LISTENING:(3,"#7c63ff",0.40,1.3),
            S.THINKING: (2,"#a78bfa",0.22,0.75),
            S.SPEAKING: (4,"#38bdf8",0.44,1.6),
        }
        cnt,col,alp,spd=ring_cfg.get(st,(1,"#6c63ff",0.13,0.45))
        BG2="#0a0a1a"
        for i in range(cnt):
            r=self.R+20+i*17+math.sin(ph*spd+i)*9
            c=self._mix(col,BG2,max(0,alp-i*0.09))
            self.create_oval(cx-r,cy-r,cx+r,cy+r,outline=c,width=2)
        palettes={
            S.IDLE:     ["#12122a","#1c1c40","#252556","#2e2e6c","#373782"],
            S.LISTENING:["#100830","#1e1050","#2c1870","#3a2090","#4828aa"],
            S.THINKING: ["#130a28","#211248","#2f1a68","#3d2288","#4b2aa2"],
            S.SPEAKING: ["#071525","#0e2240","#152f5a","#1c3c74","#23498e"],
        }
        cols=palettes.get(st,palettes[S.IDLE]); ro=self.R+pulse
        for i,c in enumerate(reversed(cols)):
            r=ro*(i+1)/len(cols)
            self.create_oval(cx-r,cy-r,cx+r,cy+r,fill=c,outline="")
        br=ro*0.2; bx=cx-ro*0.3; by=cy-ro*0.3
        self.create_oval(bx-br,by-br,bx+br,by+br,fill="#ffffff",outline="",stipple="gray25")
        icons={S.IDLE:"◉",S.LISTENING:"◎",S.THINKING:"⋯",S.SPEAKING:"◈"}
        clrs={S.IDLE:"#9090dd",S.LISTENING:"#c4a8ff",S.THINKING:"#fbbf24",S.SPEAKING:"#67d8f8"}
        self.create_text(cx,cy,text=icons.get(st,"◉"),font=("Segoe UI",20),fill=clrs.get(st,"#fff"))

    @staticmethod
    def _mix(h1,h2,a):
        def p(h):
            h=h.lstrip("#"); return int(h[:2],16),int(h[2:4],16),int(h[4:],16)
        r1,g1,b1=p(h1); r2,g2,b2=p(h2)
        return f"#{int(r1*a+r2*(1-a)):02x}{int(g1*a+g2*(1-a)):02x}{int(b1*a+b2*(1-a)):02x}"

    def destroy(self):
        self._alive=False; super().destroy()

# ─── ГЛАВНОЕ ОКНО ────────────────────────────────────────────────────────────

class LoudWindow(tk.Tk):
    def __init__(self):
        super().__init__()
        cfg=load_cfg()
        sw=self.winfo_screenwidth(); sh=self.winfo_screenheight()
        self.title("Loud")
        self.geometry(f"190x330+{cfg.get('wx',sw-210)}+{cfg.get('wy',sh-370)}")
        self.overrideredirect(True)
        self.attributes("-topmost",True)
        self.attributes("-transparentcolor",TRANSPARENT)
        self.configure(bg=TRANSPARENT)
        self.attributes("-alpha",0.96)

        self._dx=self._dy=0
        self._api_key   = cfg.get("api_key","")
        self._voice     = cfg.get("voice","мужской")
        self._model     = cfg.get("model","medium")       # whisper модель
        self._language  = cfg.get("language","ru")
        self._mic_id    = cfg.get("mic_id",None)
        self._brain_smart = cfg.get("brain_smart", True)   # умный/быстрый мозг
        self._state     = S.IDLE
        self._recorder  = Recorder(device=self._mic_id)
        self._tg_bot_running=False
        self._tg_app=None

        set_active_monitor(cfg.get("active_monitor", 0))

        self._build()
        self._update_state(S.IDLE)
        self._start_hotkey()
        threading.Thread(target=self._mic_monitor,daemon=True).start()

        if not self._api_key:
            self.after(900,self._open_settings)

        tg_token = cfg.get("tg_bot_token","")
        if tg_token:
            self.after(2000, lambda: self._start_telegram_bot(tg_token))

    # ── UI ───────────────────────────────────────────────────────────────────

    def _build(self):
        self.hdr=tk.Frame(self,bg="#0a0a1a",height=30)
        self.hdr.pack(fill="x"); self.hdr.pack_propagate(False)
        tk.Label(self.hdr,text="  LOUD",font=("Segoe UI",10,"bold"),
                 bg="#0a0a1a",fg="#a78bfa").pack(side="left",pady=5)
        tk.Button(self.hdr,text="⚙",font=("Segoe UI",10),bg="#0a0a1a",fg="#555577",
                  bd=0,activebackground="#16162a",cursor="hand2",
                  command=self._open_settings).pack(side="right",padx=4)
        tk.Button(self.hdr,text="✕",font=("Segoe UI",10),bg="#0a0a1a",fg="#555577",
                  bd=0,activebackground="#2a0a0a",cursor="hand2",
                  command=self._quit).pack(side="right")

        for w in (self,self.hdr):
            w.bind("<ButtonPress-1>",  self._ds)
            w.bind("<B1-Motion>",      self._dm)
            w.bind("<ButtonRelease-1>",self._de)

        orb_bg=tk.Frame(self,bg="#0a0a1a"); orb_bg.pack(fill="x")
        self.orb=Orb(orb_bg,size=165); self.orb.pack(anchor="center",pady=4)
        self.orb.bind("<ButtonPress-1>",  self._ds)
        self.orb.bind("<B1-Motion>",      self._dm)
        self.orb.bind("<ButtonRelease-1>",self._de)
        self.orb.bind("<Button-3>",self._ctx)

        self.lbl=tk.Label(self,text="Right Alt — говори",
                          font=("Segoe UI",9),bg="#0a0a1a",fg="#555577")
        self.lbl.pack(fill="x",pady=(0,2))

        self.mic_bar=tk.Label(self,text="🎙 ░░░░░░░░░░",
                              font=("Consolas",8),bg="#0a0a1a",fg="#333355")
        self.mic_bar.pack(fill="x")

        self.resp=tk.Label(self,text="",font=("Segoe UI",8),
                           bg="#0d0d20",fg="#c0c0ff",
                           wraplength=172,justify="center",padx=6,pady=5)
        self.resp.pack(fill="x",padx=6,pady=4)

        self.bind("<Button-3>",self._ctx)
        self.hdr.bind("<Button-3>",self._ctx)

    def _ds(self,e): self._dx=e.x_root-self.winfo_x(); self._dy=e.y_root-self.winfo_y()
    def _dm(self,e): self.geometry(f"+{e.x_root-self._dx}+{e.y_root-self._dy}")
    def _de(self,e): save_cfg({"wx":self.winfo_x(),"wy":self.winfo_y()})

    def _ctx(self,e):
        m=tk.Menu(self,tearoff=0,bg="#16162a",fg="#f0efff",
                  activebackground="#6c63ff",font=("Segoe UI",10))
        m.add_command(label="⚙  Настройки",    command=self._open_settings)
        m.add_command(label="🎙  Тест микрофона",command=self._test_mic_popup)
        m.add_separator()
        m.add_command(label="❌  Закрыть",      command=self._quit)
        m.tk_popup(e.x_root,e.y_root)

    def _quit(self):
        self.destroy(); os._exit(0)

    # ── Мониторинг микрофона ─────────────────────────────────────────────────

    def _mic_monitor(self):
        while True:
            try:
                rec=sd.rec(int(0.1*16000),samplerate=16000,channels=1,
                           dtype="float32",device=self._mic_id)
                sd.wait()
                lv=float(np.abs(rec).mean())
                bars=int(min(10,lv*180))
                col="#22c55e" if bars>1 else "#333355"
                bar="█"*bars+"░"*(10-bars)
                self.after(0,lambda b=bar,c=col:self.mic_bar.configure(text=f"🎙 {b}",fg=c))
            except: pass
            time.sleep(0.1)

    def _test_mic_popup(self):
        ok,lv=test_microphone(self._mic_id)
        import tkinter.messagebox as mb
        mb.showinfo("Тест",f"{'✅ Работает' if ok else '❌ Не слышит'}. Уровень: {lv:.4f}")

    # ── Горячая клавиша: Правый Alt ──────────────────────────────────────────

    def _start_hotkey(self):
        def on_press():
            if self._state == S.IDLE:
                self.after(0, self._begin_listen)
        def on_release():
            if self._state == S.LISTENING:
                self.after(0, self._finish_listen)
        def status(msg):
            self.after(0, self._set_resp, msg)

        threading.Thread(target=start_hotkey,
                         args=(on_press, on_release, status), daemon=True).start()
        self.bind_all("<space>", lambda e: on_press() if self._state==S.IDLE else None)
        self.bind_all("<KeyRelease-space>", lambda e: on_release() if self._state==S.LISTENING else None)

    # ── Состояние ────────────────────────────────────────────────────────────

    def _update_state(self,st):
        self._state=st; self.orb.state=st
        cfg_s={
            S.IDLE:      ("Держи Right Alt и говори","#555577"),
            S.LISTENING: ("Слушаю... (отпусти Alt)","#a78bfa"),
            S.THINKING:  ("Думаю...","#fbbf24"),
            S.SPEAKING:  ("Говорю...","#38bdf8"),
        }
        txt,col=cfg_s.get(st,("...","#555577"))
        self.lbl.configure(text=txt,fg=col)

    def _set_resp(self,text):
        short=text[:90]+"…" if len(text)>90 else text
        self.resp.configure(text=short)

    def _reset(self):
        self.after(0,self._update_state,S.IDLE)

    # ── Запись ───────────────────────────────────────────────────────────────

    def _begin_listen(self):
        if self._state!=S.IDLE: return
        self._update_state(S.LISTENING)
        if not self._recorder.start():
            self._reset(); self._set_resp("❌ Ошибка микрофона")

    def _finish_listen(self):
        if self._state!=S.LISTENING: return
        audio=self._recorder.stop()
        if not audio:
            self._reset(); self._set_resp("🔇 Не услышал"); return
        self._update_state(S.THINKING)
        threading.Thread(target=self._process,args=(audio,),daemon=True).start()

    # ── Обработка ────────────────────────────────────────────────────────────

    def _process(self,audio_path):
        timer=threading.Timer(40.0,lambda:(
            self.after(0,self._set_resp,"⏱ Таймаут"),
            self.after(0,self._reset)))
        timer.start()
        try:
            self.after(0,self._set_resp,"⏳ Распознаю...")
            try:
                text=transcribe_file(audio_path,self._model,self._language)
            except Exception as e:
                self.after(0,self._set_resp,f"❌ Whisper: {str(e)[:50]}")
                self.after(0,self._reset); return

            if not text or not text.strip():
                self.after(0,self._set_resp,"🔇 Ничего не распознал")
                self.after(0,self._reset); return

            clean=text.strip()
            for w in ["лоуд","loud","лауд","load"]:
                if clean.lower().startswith(w):
                    clean=clean[len(w):].strip(",. "); break
            if not clean: clean=text.strip()

            self.after(0,self._set_resp,f"🎙 «{clean[:50]}»")

            if not self._api_key:
                self.after(0,self._set_resp,"⚙️ Нужен API ключ")
                self.after(0,self._reset); return

            self.after(0,self._set_resp,"🤖 Думаю..." + (" (умный режим)" if self._brain_smart else ""))
            try:
                action  =ask_loud(clean,self._api_key,smart=self._brain_smart)
                response=execute_action(action,self._api_key)
            except Exception as e:
                response=f"❌ {str(e)[:80]}"

            self.after(0,self._set_resp,response)
            self.after(0,self._update_state,S.SPEAKING)
            speak_async(response,self._voice,
                        on_done=lambda:self.after(0,self._reset))
        except Exception as e:
            self.after(0,self._set_resp,f"❌ {str(e)[:80]}")
            self.after(0,self._reset)
        finally:
            timer.cancel()

    # ── Telegram бот ─────────────────────────────────────────────────────────

    def _start_telegram_bot(self, token: str):
        if self._tg_bot_running: return
        self._tg_bot_running = True
        threading.Thread(target=self._run_tg_bot, args=(token,), daemon=True).start()

    def _run_tg_bot(self, token: str):
        try:
            import asyncio
            asyncio.run(self._tg_async(token))
        except Exception as e:
            self._tg_bot_running = False
            self.after(0, self._set_resp, f"⚠️ Бот: {str(e)[:60]}")

    async def _tg_async(self, token: str):
        import asyncio
        from telegram.ext import Application, CommandHandler, MessageHandler, CallbackQueryHandler, filters
        from loud_bot import (cmd_start, cmd_screenshot, handle_callback,
                              handle_voice, handle_text)
        app = Application.builder().token(token).build()
        app.add_handler(CommandHandler("start",      cmd_start))
        app.add_handler(CommandHandler("screenshot", cmd_screenshot))
        app.add_handler(CallbackQueryHandler(handle_callback))
        app.add_handler(MessageHandler(filters.VOICE, handle_voice))
        app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_text))
        self._tg_app = app
        self.after(0, self._set_resp, "📱 Telegram бот запущен!")
        await app.initialize()
        await app.start()
        await app.updater.start_polling(drop_pending_updates=True)
        while self._tg_bot_running:
            await asyncio.sleep(1)
        await app.updater.stop()
        await app.stop()
        await app.shutdown()

    def _stop_telegram_bot(self):
        self._tg_bot_running = False
        self._set_resp("📱 Бот остановлен")

    # ── Настройки ────────────────────────────────────────────────────────────

    def _open_settings(self): SettingsWindow(self)

# ─── НАСТРОЙКИ ───────────────────────────────────────────────────────────────

class SettingsWindow(ctk.CTkToplevel):
    B="#080810";C="#16162a";A="#6c63ff";A2="#a78bfa"
    T="#f0efff";M="#555577";SR="#10101e";BR="#1e1e38"

    def __init__(self,app):
        super().__init__(); self.app=app
        self.title("Loud — Настройки"); self.geometry("440x760")
        self.configure(fg_color=self.B); self.attributes("-topmost",True); self.grab_set()

        scroll = ctk.CTkScrollableFrame(self, fg_color=self.B)
        scroll.pack(fill="both", expand=True)

        ctk.CTkLabel(scroll,text="⚙  Настройки Loud",
                     font=("Segoe UI",16,"bold"),text_color=self.T).pack(pady=(16,10))

        # API
        f1=ctk.CTkFrame(scroll,fg_color=self.C,corner_radius=12); f1.pack(fill="x",padx=16,pady=(0,8))
        ctk.CTkLabel(f1,text="🔑  Groq API ключ",
                     font=("Segoe UI",12,"bold"),text_color=self.A2).pack(anchor="w",padx=14,pady=(10,2))
        ctk.CTkLabel(f1,text="Бесплатно: console.groq.com → API Keys",
                     font=("Segoe UI",10),text_color=self.M).pack(anchor="w",padx=14)
        self.kv=ctk.StringVar(value=app._api_key)
        self.ke=ctk.CTkEntry(f1,textvariable=self.kv,show="•",placeholder_text="gsk_...",
                              font=("Segoe UI",12),height=34,
                              fg_color=self.SR,border_color=self.BR,text_color=self.T)
        self.ke.pack(fill="x",padx=14,pady=(6,4))
        r1=ctk.CTkFrame(f1,fg_color="transparent"); r1.pack(fill="x",padx=14,pady=(0,10))
        ctk.CTkButton(r1,text="💾 Сохранить",command=self._save_key,
                      fg_color=self.A,hover_color=self.A2,
                      font=("Segoe UI",12,"bold"),height=32,width=130).pack(side="left")
        ctk.CTkButton(r1,text="👁",
                      command=lambda:self.ke.configure(show="" if self.ke.cget("show")=="•" else "•"),
                      fg_color="#374151",hover_color="#4b5563",
                      font=("Segoe UI",12),height=32,width=40).pack(side="left",padx=8)

        # Умный/быстрый мозг
        f_brain=ctk.CTkFrame(scroll,fg_color=self.C,corner_radius=12); f_brain.pack(fill="x",padx=16,pady=(0,8))
        ctk.CTkLabel(f_brain,text="🧠  Режим мышления",
                     font=("Segoe UI",12,"bold"),text_color=self.A2).pack(anchor="w",padx=14,pady=(10,4))
        ctk.CTkLabel(f_brain,
                     text="Умный — точнее понимает команды и контекст (llama-3.3-70b)\n"
                          "Быстрый — мгновенный отклик, проще ошибается (llama-3.1-8b)",
                     font=("Segoe UI",10),text_color=self.M,justify="left").pack(anchor="w",padx=14)
        self.brain_v=ctk.StringVar(value="smart" if app._brain_smart else "fast")
        rb=ctk.CTkFrame(f_brain,fg_color="transparent"); rb.pack(fill="x",padx=14,pady=(6,10))
        ctk.CTkRadioButton(rb,text="🧠 Умный (рекомендуется)",variable=self.brain_v,value="smart",
                           font=("Segoe UI",12),text_color=self.T,
                           fg_color=self.A,hover_color=self.A2).pack(anchor="w",pady=2)
        ctk.CTkRadioButton(rb,text="⚡ Быстрый",variable=self.brain_v,value="fast",
                           font=("Segoe UI",12),text_color=self.T,
                           fg_color=self.A,hover_color=self.A2).pack(anchor="w",pady=2)

        # Микрофон
        fm=ctk.CTkFrame(scroll,fg_color=self.C,corner_radius=12); fm.pack(fill="x",padx=16,pady=(0,8))
        ctk.CTkLabel(fm,text="🎙  Микрофон",
                     font=("Segoe UI",12,"bold"),text_color=self.A2).pack(anchor="w",padx=14,pady=(10,4))
        mics=list_microphones()
        self._mnames=["Системный по умолчанию"]+[f"{m['id']}: {m['name'][:32]}" for m in mics]
        self._mids=[None]+[m["id"] for m in mics]
        cur=0
        if app._mic_id in self._mids: cur=self._mids.index(app._mic_id)
        self.mic_v=ctk.StringVar(value=self._mnames[cur])
        ctk.CTkOptionMenu(fm,variable=self.mic_v,values=self._mnames,
                          fg_color=self.SR,button_color=self.A,
                          font=("Segoe UI",11),width=390,dynamic_resizing=False).pack(padx=14,pady=(0,4))
        rm=ctk.CTkFrame(fm,fg_color="transparent"); rm.pack(fill="x",padx=14,pady=(0,10))
        ctk.CTkButton(rm,text="🔊 Тест",command=self._test_mic,
                      fg_color="#374151",hover_color="#4b5563",
                      font=("Segoe UI",12,"bold"),height=32,width=100).pack(side="left")
        self.mic_res=ctk.CTkLabel(rm,text="",font=("Segoe UI",11),text_color=self.M)
        self.mic_res.pack(side="left",padx=10)

        # Голос + модель распознавания
        f2=ctk.CTkFrame(scroll,fg_color=self.C,corner_radius=12); f2.pack(fill="x",padx=16,pady=(0,8))
        ctk.CTkLabel(f2,text="🔊  Голос  /  🗣 Модель распознавания речи",
                     font=("Segoe UI",12,"bold"),text_color=self.A2).pack(anchor="w",padx=14,pady=(10,4))
        ctk.CTkLabel(f2,text="medium — точнее слышит ✅  |  small — быстрее, чуть хуже слышит",
                     font=("Segoe UI",10),text_color=self.M).pack(anchor="w",padx=14)
        r2=ctk.CTkFrame(f2,fg_color="transparent"); r2.pack(fill="x",padx=14,pady=(6,10))
        self.vv=ctk.StringVar(value=app._voice)
        for v in ["мужской","женский"]:
            ctk.CTkRadioButton(r2,text=v.capitalize(),variable=self.vv,value=v,
                               font=("Segoe UI",12),text_color=self.T,
                               fg_color=self.A,hover_color=self.A2).pack(side="left",padx=(0,14))
        self.mv=ctk.StringVar(value=app._model)
        ctk.CTkOptionMenu(r2,variable=self.mv,values=["tiny","base","small","medium","large-v3"],
                          fg_color=self.SR,button_color=self.A,
                          font=("Segoe UI",12),width=110).pack(side="left",padx=(14,0))
        self.lv=ctk.StringVar(value=app._language)
        ctk.CTkOptionMenu(r2,variable=self.lv,values=["ru","en","auto"],
                          fg_color=self.SR,button_color=self.A,
                          font=("Segoe UI",12),width=70).pack(side="left",padx=6)

        # Монитор для Vision
        fmon=ctk.CTkFrame(scroll,fg_color=self.C,corner_radius=12); fmon.pack(fill="x",padx=16,pady=(0,8))
        ctk.CTkLabel(fmon,text="🖥  Монитор для Vision (экранные команды)",
                     font=("Segoe UI",12,"bold"),text_color=self.A2).pack(anchor="w",padx=14,pady=(10,4))
        monitors=get_monitors()
        self._mon_names=[f"Монитор {i+1}{' (основной)' if m['primary'] else ''}: {m['w']}×{m['h']}"
                         for i,m in enumerate(monitors)]
        from actions import _active_monitor_idx
        cur_m = min(_active_monitor_idx, len(self._mon_names)-1)
        self.mon_v=ctk.StringVar(value=self._mon_names[cur_m])
        ctk.CTkOptionMenu(fmon,variable=self.mon_v,values=self._mon_names,
                          fg_color=self.SR,button_color=self.A,
                          font=("Segoe UI",11),width=390,dynamic_resizing=False).pack(padx=14,pady=(0,4))
        ctk.CTkLabel(fmon,text="Можно также сказать «смотри на второй монитор» голосом.",
                     font=("Segoe UI",10),text_color=self.M).pack(anchor="w",padx=14,pady=(0,10))

        # Тест текстом
        f3=ctk.CTkFrame(scroll,fg_color=self.C,corner_radius=12); f3.pack(fill="x",padx=16,pady=(0,8))
        ctk.CTkLabel(f3,text="⌨️  Тест текстом",
                     font=("Segoe UI",12,"bold"),text_color=self.A2).pack(anchor="w",padx=14,pady=(10,4))
        self.tv=ctk.StringVar()
        ctk.CTkEntry(f3,textvariable=self.tv,placeholder_text="Открой YouTube...",
                     font=("Segoe UI",12),height=32,
                     fg_color=self.SR,border_color=self.BR,text_color=self.T).pack(
            fill="x",padx=14,pady=(0,4))
        r3=ctk.CTkFrame(f3,fg_color="transparent"); r3.pack(fill="x",padx=14,pady=(0,10))
        ctk.CTkButton(r3,text="▶ Выполнить",command=self._run_text,
                      fg_color=self.A,hover_color=self.A2,
                      font=("Segoe UI",12,"bold"),height=32,width=140).pack(side="left")

        # Автозапуск
        f4=ctk.CTkFrame(scroll,fg_color=self.C,corner_radius=12); f4.pack(fill="x",padx=16,pady=(0,8))
        ctk.CTkLabel(f4,text="🚀  Автозапуск",
                     font=("Segoe UI",12,"bold"),text_color=self.A2).pack(anchor="w",padx=14,pady=(10,4))
        r4=ctk.CTkFrame(f4,fg_color="transparent"); r4.pack(fill="x",padx=14,pady=(0,10))
        ctk.CTkButton(r4,text="✅ Включить",command=self._autostart_on,
                      fg_color="#16a34a",hover_color="#15803d",
                      font=("Segoe UI",12,"bold"),height=32,width=130).pack(side="left")
        ctk.CTkButton(r4,text="❌ Убрать",command=self._autostart_off,
                      fg_color="#374151",hover_color="#4b5563",
                      font=("Segoe UI",12,"bold"),height=32,width=90).pack(side="left",padx=8)

        # Telegram бот
        f5=ctk.CTkFrame(scroll,fg_color=self.C,corner_radius=12); f5.pack(fill="x",padx=16,pady=(0,8))
        ctk.CTkLabel(f5,text="📱  Telegram бот (управление с телефона)",
                     font=("Segoe UI",12,"bold"),text_color=self.A2).pack(anchor="w",padx=14,pady=(10,2))
        ctk.CTkLabel(f5,text="1. @BotFather → /newbot\n2. Вставь токен ниже\n3. «Запустить бот»",
                     font=("Segoe UI",10),text_color=self.M,justify="left").pack(anchor="w",padx=14)
        self.tg_v=ctk.StringVar(value=load_cfg().get("tg_bot_token",""))
        ctk.CTkEntry(f5,textvariable=self.tg_v,placeholder_text="123456:ABC-токен...",
                     font=("Segoe UI",11),height=32,
                     fg_color=self.SR,border_color=self.BR,text_color=self.T).pack(
            fill="x",padx=14,pady=(6,4))
        r5=ctk.CTkFrame(f5,fg_color="transparent"); r5.pack(fill="x",padx=14,pady=(0,10))
        ctk.CTkButton(r5,text="🤖 Запустить бот",command=self._start_tg_bot,
                      fg_color="#0ea5e9",hover_color="#0284c7",
                      font=("Segoe UI",12,"bold"),height=32,width=150).pack(side="left")
        ctk.CTkButton(r5,text="⏹ Стоп",command=self._stop_tg_bot,
                      fg_color="#374151",hover_color="#4b5563",
                      font=("Segoe UI",12,"bold"),height=32,width=80).pack(side="left",padx=8)
        self.tg_status=ctk.CTkLabel(r5,text="",font=("Segoe UI",10),text_color=self.M)
        self.tg_status.pack(side="left",padx=8)
        self._update_tg_status()

        ctk.CTkButton(scroll,text="✅ Применить",command=self._apply,
                      fg_color=self.A,hover_color=self.A2,
                      font=("Segoe UI",13,"bold"),height=38,width=170).pack(pady=12)

    def _save_key(self):
        k=self.kv.get().strip(); self.app._api_key=k; save_api_key(k)
        try: self.mic_res.configure(text="✅ Сохранён",text_color="#22c55e")
        except: pass

    def _test_mic(self):
        try: self.mic_res.configure(text="Тест...",text_color=self.M)
        except: return
        idx=self._mids[self._mnames.index(self.mic_v.get())]
        def run():
            ok,lv=test_microphone(idx,1.5)
            bars=int(min(10,lv*200))
            txt=f"{'✅' if ok else '❌'} [{'█'*bars+'░'*(10-bars)}]"
            try: self.mic_res.configure(text=txt,text_color="#22c55e" if ok else "#ef4444")
            except: pass
        threading.Thread(target=run,daemon=True).start()

    def _run_text(self):
        txt=self.tv.get().strip()
        if not txt or not self.app._api_key: return
        smart = self.brain_v.get()=="smart"
        self.destroy()
        def work():
            try:
                action=ask_loud(txt,self.app._api_key,smart=smart)
                resp=execute_action(action,self.app._api_key)
            except Exception as e: resp=str(e)
            self.app.after(0,self.app._set_resp,resp)
            self.app.after(0,self.app._update_state,S.SPEAKING)
            speak_async(resp,self.app._voice,
                        on_done=lambda:self.app.after(0,self.app._reset))
        threading.Thread(target=work,daemon=True).start()

    def _update_tg_status(self):
        running = getattr(self.app, "_tg_bot_running", False)
        try:
            self.tg_status.configure(
                text="🟢 Работает" if running else "⚫ Не запущен",
                text_color="#22c55e" if running else self.M)
        except: pass

    def _start_tg_bot(self):
        token = self.tg_v.get().strip()
        if not token:
            try: self.tg_status.configure(text="❌ Введи токен",text_color="#ef4444")
            except: pass
            return
        save_cfg({"tg_bot_token": token})
        self.app._start_telegram_bot(token)
        self.after(500, self._update_tg_status)

    def _stop_tg_bot(self):
        self.app._stop_telegram_bot()
        self.after(200, self._update_tg_status)

    def _autostart_on(self):
        script=str(Path(__file__).parent/"start_silent.bat")
        try:
            import winreg
            k=winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                             r"Software\Microsoft\Windows\CurrentVersion\Run",
                             0,winreg.KEY_SET_VALUE)
            winreg.SetValueEx(k,"Loud",0,winreg.REG_SZ,f'"{script}"')
            winreg.CloseKey(k)
            import tkinter.messagebox as mb
            mb.showinfo("✅","Loud запускается при включении ПК!")
        except Exception as e:
            import tkinter.messagebox as mb; mb.showerror("Ошибка",str(e))

    def _autostart_off(self):
        try:
            import winreg
            k=winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                             r"Software\Microsoft\Windows\CurrentVersion\Run",
                             0,winreg.KEY_SET_VALUE)
            winreg.DeleteValue(k,"Loud"); winreg.CloseKey(k)
        except: pass

    def _apply(self):
        idx=self._mids[self._mnames.index(self.mic_v.get())]
        self.app._mic_id=idx
        self.app._recorder=Recorder(device=idx)
        self.app._voice=self.vv.get()
        self.app._model=self.mv.get()
        self.app._language=self.lv.get()
        self.app._brain_smart = (self.brain_v.get()=="smart")

        mon_idx=next((i for i,n in enumerate(self._mon_names) if n==self.mon_v.get()),0)
        set_active_monitor(mon_idx)

        save_cfg({"voice":self.app._voice,"model":self.app._model,
                  "language":self.app._language,"mic_id":idx,
                  "brain_smart":self.app._brain_smart,
                  "active_monitor":mon_idx})
        self.destroy()

if __name__=="__main__":
    app=LoudWindow()
    app.mainloop()
