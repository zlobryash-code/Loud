"""Loud — голос. Whisper medium по умолчанию + улучшенные параметры распознавания."""
import asyncio, os, subprocess, tempfile, threading, time, warnings
from pathlib import Path
os.environ["HF_HUB_DISABLE_SYMLINKS_WARNING"] = "1"
warnings.filterwarnings("ignore")

import numpy as np
import sounddevice as sd
import soundfile as sf

SAMPLE_RATE = 16000

def list_microphones():
    return [{"id":i,"name":d["name"]}
            for i,d in enumerate(sd.query_devices())
            if d["max_input_channels"]>0]

def test_microphone(device_id=None, seconds=1.0):
    try:
        rec=sd.rec(int(SAMPLE_RATE*seconds),samplerate=SAMPLE_RATE,
                   channels=1,dtype="float32",device=device_id)
        sd.wait()
        lv=float(np.abs(rec).mean())
        return lv>0.0001, lv
    except Exception:
        return False, 0.0

# ─── ЗАПИСЬ ──────────────────────────────────────────────────────────────────

class Recorder:
    def __init__(self, device=None):
        self.device=device; self._frames=[]; self._active=False
        self._stream=None; self._lock=threading.Lock()

    def start(self):
        with self._lock: self._frames=[]; self._active=True
        try:
            self._stream=sd.InputStream(samplerate=SAMPLE_RATE,channels=1,
                dtype="float32",callback=self._cb,blocksize=1024,device=self.device)
            self._stream.start(); return True
        except: self._active=False; return False

    def _cb(self,indata,frames,t,status):
        with self._lock:
            if self._active: self._frames.append(indata.copy())

    def stop(self):
        self._active=False
        if self._stream:
            try: self._stream.stop(); self._stream.close()
            except: pass
            self._stream=None
        with self._lock: frames=list(self._frames)
        if not frames: return None
        audio=np.concatenate(frames).flatten()
        if len(audio)<SAMPLE_RATE*0.2: return None
        tmp=tempfile.NamedTemporaryFile(suffix=".wav",delete=False)
        sf.write(tmp.name,audio,SAMPLE_RATE); return tmp.name

# ─── WHISPER ─────────────────────────────────────────────────────────────────

_cache={}
def get_whisper(size="medium"):
    if size not in _cache:
        from faster_whisper import WhisperModel
        _cache[size]=WhisperModel(size,device="cpu",compute_type="int8")
    return _cache[size]

def transcribe_file(path, model_size="medium", language="ru"):
    """
    Распознаёт речь с улучшенными параметрами точности:
    - beam_size=5 (было 3) — модель рассматривает больше вариантов
    - best_of=5 — выбирает лучший из нескольких прогонов
    - condition_on_previous_text=False — убирает "зацикливание"/галлюцинации
    - vad с более чувствительными порогами тишины
    """
    try:
        m = get_whisper(model_size)
        segs, _ = m.transcribe(
            path,
            beam_size=5,
            best_of=5,
            language=None if language=="auto" else language,
            vad_filter=True,
            vad_parameters=dict(min_silence_duration_ms=300, speech_pad_ms=200),
            condition_on_previous_text=False,
            temperature=0.0,
            no_speech_threshold=0.5,
        )
        return " ".join(s.text.strip() for s in segs).strip()
    finally:
        Path(path).unlink(missing_ok=True)

# ─── TTS ─────────────────────────────────────────────────────────────────────

VOICES={"мужской":"ru-RU-DmitryNeural","женский":"ru-RU-SvetlanaNeural"}
_tts_lock=threading.Lock()

def speak(text,voice="мужской"):
    vn=VOICES.get(voice,VOICES["мужской"])
    tmp=tempfile.NamedTemporaryFile(suffix=".mp3",delete=False); tmp.close()
    try:
        try: asyncio.run(_gen(text,vn,tmp.name)); _play(tmp.name)
        except: _pyttsx(text)
    finally: Path(tmp.name).unlink(missing_ok=True)

async def _gen(text,voice,path):
    import edge_tts
    await edge_tts.Communicate(text,voice,rate="+5%").save(path)

def _play(path):
    try:
        data,sr=sf.read(path); sd.play(data,sr); sd.wait()
    except:
        subprocess.run(["powershell","-c",
            f"(New-Object Media.SoundPlayer '{path}').PlaySync()"],capture_output=True)

def _pyttsx(text):
    try:
        import pyttsx3; e=pyttsx3.init(); e.setProperty("rate",170)
        for v in e.getProperty("voices"):
            if "ru" in v.id.lower(): e.setProperty("voice",v.id); break
        e.say(text); e.runAndWait()
    except: pass

def speak_async(text,voice="мужской",on_done=None):
    def run():
        with _tts_lock: speak(text,voice)
        if on_done: on_done()
    threading.Thread(target=run,daemon=True).start()
