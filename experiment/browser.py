"""Interface avec le navigateur (via Pyodide) : écran, boucle d'images, clavier, audio.

Aucune logique d'expérience ici : voir stimulus.py (un essai) et flash_sound.py (déroulement).
"""
import asyncio
import math

import js
from js import document, window, performance
from pyodide.ffi import create_proxy, to_js

import config as C


def is_null(x):
    """Vrai pour None, JavaScript null (pyodide.ffi.jsnull, Pyodide >= 0.27) ou undefined."""
    return x is None or type(x).__name__ == "JsNull"


def js_obj(d):
    """Convertit un dict Python en objet JavaScript."""
    return to_js(d, dict_converter=js.Object.fromEntries)


def url_params():
    p = js.URLSearchParams.new(window.location.search)
    return {k: p.get(k) for k in ("short", "debug", "mode") if p.has(k)}


PARAMS = url_params()
DEBUG = PARAMS.get("debug") == "1"


def log(*args):
    if DEBUG:
        js.console.log("[flash-son]", *[str(a) for a in args])


def set_phase(name):
    """Expose la phase en cours (utilisé par le test automatique headless)."""
    document.body.dataset.phase = name


def esc(s):
    return (str(s).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
            .replace('"', "&quot;"))


def now_iso():
    return js.Date.new().toISOString()


def fmt(x, nd=2):
    if x is None:
        return ""
    if isinstance(x, float):
        if math.isnan(x):
            return ""
        return f"{x:.{nd}f}"
    return x


def loop():
    return asyncio.get_event_loop()


class Stage:
    def __init__(self):
        self.canvas = document.getElementById("stage")
        self.ui = document.getElementById("ui")
        self.ctx = self.canvas.getContext("2d", js_obj({"alpha": False}))
        self.progress = None
        self._resize_proxy = create_proxy(lambda *a: self.resize())
        window.addEventListener("resize", self._resize_proxy)
        self.resize()

    def resize(self):
        self.dpr = window.devicePixelRatio or 1
        self.W = window.innerWidth
        self.H = window.innerHeight
        self.canvas.width = int(self.W * self.dpr)
        self.canvas.height = int(self.H * self.dpr)
        self.canvas.style.width = f"{self.W}px"
        self.canvas.style.height = f"{self.H}px"
        self.ctx.setTransform(self.dpr, 0, 0, self.dpr, 0, 0)
        self.clear()

    def show_html(self, html):
        self.ui.innerHTML = html
        self.ui.style.display = "flex"
        self.ui.scrollTop = 0
        document.body.classList.remove("task")

    def hide_html(self):
        self.ui.style.display = "none"
        self.ui.innerHTML = ""
        document.body.classList.add("task")

    def clear(self, fixation=True):
        c = self.ctx
        c.fillStyle = C.BACKGROUND_COLOR
        c.fillRect(0, 0, self.W, self.H)
        if self.progress is not None:
            c.fillStyle = "#1c1c1c"
            c.fillRect(0, 0, self.W, 4)
            c.fillStyle = "#3a3a3a"
            c.fillRect(0, 0, self.W * self.progress, 4)
        if fixation:
            self.fixation()

    def fixation(self):
        c = self.ctx
        s = C.FIXATION_SIZE_H * self.H / 2
        cx, cy = self.W / 2, self.H / 2
        c.strokeStyle = C.FIXATION_COLOR
        c.lineWidth = max(2, self.H * 0.004)
        c.beginPath()
        c.moveTo(cx - s, cy)
        c.lineTo(cx + s, cy)
        c.moveTo(cx, cy - s)
        c.lineTo(cx, cy + s)
        c.stroke()

    def disk(self):
        c = self.ctx
        r = C.DISK_DIAMETER_H * self.H / 2
        c.fillStyle = C.DISK_COLOR
        c.beginPath()
        c.arc(self.W / 2, self.H / 2 + C.DISK_Y_OFFSET_H * self.H, r, 0, 2 * math.pi)
        c.fill()

    def text(self, lines, y_frac=0.5, size_frac=0.045, color="#e8e8e8"):
        c = self.ctx
        c.fillStyle = color
        c.textAlign = "center"
        c.textBaseline = "middle"
        size = max(16, int(self.H * size_frac))
        c.font = f"{size}px system-ui, -apple-system, Segoe UI, Roboto, sans-serif"
        y0 = self.H * y_frac - (len(lines) - 1) * size * 0.75
        for i, line in enumerate(lines):
            c.fillText(line, self.W / 2, y0 + i * size * 1.5)


class FrameLoop:
    def __init__(self):
        self.handler = None
        self.pending = False      # une seule chaîne de rappels rAF à la fois
        self._proxy = create_proxy(self._on_frame)

    def run(self, handler):
        """handler(ts) -> True pour continuer, False pour s'arrêter."""
        self.handler = handler
        if not self.pending:
            self.pending = True
            window.requestAnimationFrame(self._proxy)

    def _on_frame(self, ts):
        self.pending = False
        h = self.handler
        if h is None:
            return
        try:
            keep = h(ts)
        except Exception as e:  # on ne veut jamais bloquer la boucle silencieusement
            js.console.error("Erreur dans la boucle d'images : " + repr(e))
            keep = False
        if keep:
            self.pending = True
            window.requestAnimationFrame(self._proxy)
        elif self.handler is h:
            self.handler = None


class Keyboard:
    def __init__(self):
        self.waiter = None
        self._proxy = create_proxy(self._on_key)
        document.addEventListener("keydown", self._proxy)

    def _on_key(self, ev):
        if self.waiter is None:
            return
        fut, codes = self.waiter
        code = ev.code
        if code in codes or (code == "" and ev.key in codes):
            ev.preventDefault()
            self.waiter = None
            document.body.dataset.waiting = ""
            if not fut.done():
                fut.set_result((code, float(ev.timeStamp)))

    async def wait(self, codes):
        fut = loop().create_future()
        self.waiter = (fut, set(codes))
        document.body.dataset.waiting = ",".join(sorted(codes))  # utilisé par le test automatique
        return await fut


class Audio:
    def __init__(self):
        AC = getattr(window, "AudioContext", None) or getattr(window, "webkitAudioContext", None)
        if AC is None:
            raise RuntimeError("Ce navigateur ne gère pas la Web Audio API.")
        try:
            self.ctx = AC.new(js_obj({"latencyHint": "interactive"}))
        except Exception:
            self.ctx = AC.new()
        self.out = self.ctx.createGain()
        self.out.connect(self.ctx.destination)
        self.sample_rate = float(self.ctx.sampleRate)
        self.beep = self.make_tone(C.BEEP_FREQ_HZ, C.BEEP_DURATION_MS, C.BEEP_RAMP_MS, C.BEEP_GAIN)
        self.timing_tone = self.make_tone(440, 100, 5, 0.4)

    def make_tone(self, freq, dur_ms, ramp_ms, amp):
        sr = self.sample_rate
        n = max(1, int(round(sr * dur_ms / 1000)))
        nr = max(1, int(round(sr * ramp_ms / 1000)))
        samples = []
        for i in range(n):
            env = 1.0
            if i < nr:
                env = 0.5 * (1 - math.cos(math.pi * i / nr))
            elif i >= n - nr:
                env = 0.5 * (1 - math.cos(math.pi * (n - 1 - i) / nr))
            samples.append(amp * env * math.sin(2 * math.pi * freq * i / sr))
        buf = self.ctx.createBuffer(1, n, sr)
        buf.copyToChannel(js.Float32Array.new(to_js(samples)), 0)
        return buf

    def resume(self):
        """À appeler pendant un clic (geste utilisateur), sinon le son reste bloqué."""
        try:
            self.ctx.resume()
        except Exception:
            pass

    def latencies(self):
        out_lat = getattr(self.ctx, "outputLatency", None)
        base_lat = getattr(self.ctx, "baseLatency", None)
        return (float(out_lat) * 1000 if out_lat is not None else float("nan"),
                float(base_lat) * 1000 if base_lat is not None else float("nan"))

    def clock_offset(self):
        """Relation entre l'horloge audio et l'horloge de la page (ms).

        Retourne (offset_ms, méthode) avec : t_audio_s = (t_perf_ms + offset_ms) / 1000,
        où t_audio_s est l'instant à programmer pour que le son SORTE à t_perf_ms.
        """
        try:
            ots = self.ctx.getOutputTimestamp()
            ct, pt = float(ots.contextTime), float(ots.performanceTime)
            if ct > 0 and pt > 0:
                return ct * 1000 - pt, "outputTimestamp"
        except Exception:
            pass
        out_lat, base_lat = self.latencies()
        lat = out_lat if not math.isnan(out_lat) else (base_lat if not math.isnan(base_lat) else 0.0)
        return float(self.ctx.currentTime) * 1000 - float(performance.now()) - lat, "currentTime-latency"

    def schedule(self, buf, t_audio_s):
        src = self.ctx.createBufferSource()
        src.buffer = buf
        src.connect(self.out)
        src.start(t_audio_s)
        return src
