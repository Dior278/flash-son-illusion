"""Présentation d'un essai audio-visuel, image par image, via requestAnimationFrame."""
import statistics

from js import document

import config as C
from browser import is_null, loop


class StimTrial:
    """Présente n flashs et n bips, puis affiche la question.

    Instants relatifs à l'affichage du premier flash (t = 0) : flashs à 0 et,
    s'il y en a deux, k images plus tard ; bips à 0 et, s'il y en a deux, après beep_soa_ms.
    """

    def __init__(self, exp, n_flashes, n_beeps, beep_soa_ms, flash_soa_ms, iti_ms, prompt_lines):
        """Prépare les paramètres temporels d'un essai."""
        self.exp, self.stage, self.audio = exp, exp.stage, exp.audio
        self.nf, self.nb = n_flashes, n_beeps
        self.beep_soa = beep_soa_ms
        self.iti = iti_ms
        self.prompt_lines = prompt_lines
        P = exp.frame_ms
        self.P = P
        self.flash_frames = max(1, int(round(C.FLASH_DURATION_MS / P)))
        self.flash_gap_frames = max(self.flash_frames + 1, int(round(flash_soa_ms / P))) if n_flashes == 2 else 0
        self.fut = loop().create_future()
        self.t_start = None
        self.T_draw = None
        self.flash_on = []
        self.flash_off = []
        self.frames_in_window = []
        self.disk_visible = False
        self.disk_frames_left = 0
        self.next_flash = 0
        self.end_ts = None
        self.diag = {}
        self.hidden_at_start = exp.hidden_count

    def plan(self, ts):
        """Programme les instants d'affichage des flashs et de déclenchement des bips."""
        P = self.P
        lead_frames = max(2, int(round(C.AUDIO_LEAD_MS / P)))
        self.T_draw = ts + lead_frames * P
        T_vis = self.T_draw + C.DISPLAY_LATENCY_FRAMES * P
        offset_ms, method = self.audio.clock_offset()
        self.offset_at_plan = offset_ms
        self.diag["audio_mapping"] = method
        self.beep_audio_times = []
        if self.nb > 0:
            beep_times = [0.0] + ([float(self.beep_soa)] if self.nb == 2 else [])
            now_ctx = float(self.audio.ctx.currentTime)
            for bt in beep_times:
                t_audio = (T_vis + bt + offset_ms) / 1000.0
                self.audio.schedule(self.audio.beep, t_audio)
                self.beep_audio_times.append(t_audio)
            lead = (self.beep_audio_times[0] - now_ctx) * 1000
            self.diag["audio_lead_ms"] = lead
            self.diag["audio_scheduled_late"] = int(lead < 5)
        else:
            self.diag["audio_lead_ms"] = float("nan")
            self.diag["audio_scheduled_late"] = 0
        flash_ends = (self.flash_gap_frames + self.flash_frames) * P if self.nf else 0
        beep_ends = (self.beep_soa if self.nb == 2 else 0) + C.BEEP_DURATION_MS if self.nb else 0
        self.end_ts = self.T_draw + max(flash_ends, beep_ends) + C.POST_STIM_MS

    def on_frame(self, ts):
        """Traite une image : fixation, flashs, puis question."""
        st = self.stage
        P = self.P
        if self.t_start is None:
            self.t_start = ts
            st.clear()
            self.plan_at = ts + max(0, self.iti - C.AUDIO_LEAD_MS)
            return True
        if self.T_draw is None:
            if ts >= self.plan_at:
                self.plan(ts)
            return True
        if ts >= self.T_draw - 2.5 * P and ts <= self.end_ts + P:
            self.frames_in_window.append(ts)
        if self.disk_visible:
            self.disk_frames_left -= 1
            if self.disk_frames_left <= 0:
                st.clear()
                self.disk_visible = False
                self.flash_off.append(ts)
        if self.next_flash < self.nf:
            target = self.T_draw + (0 if self.next_flash == 0 else self.flash_gap_frames * P)
            if ts >= target - P / 2 and not self.disk_visible:
                st.clear()
                st.disk()
                self.disk_visible = True
                self.disk_frames_left = self.flash_frames
                self.flash_on.append(ts)
                self.next_flash += 1
        if ts >= self.end_ts and not self.disk_visible and self.next_flash >= self.nf:
            st.clear(fixation=False)
            st.text(self.prompt_lines)
            self.prompt_ts = ts
            self.finish()
            return False
        return True

    def finish(self):
        """Calcule les diagnostics de timing et termine l'essai."""
        P = self.P
        d = self.diag
        d["frame_ms"] = P
        d["refresh_hz"] = 1000.0 / P
        d["flash_frames"] = self.flash_frames
        if self.flash_on:
            d["flash_late_ms"] = self.flash_on[0] - self.T_draw
            durs = [off - on for on, off in zip(self.flash_on, self.flash_off)]
            d["flash_dur_ms_actual"] = statistics.mean(durs) if durs else float("nan")
            d["flash_soa_ms_actual"] = (self.flash_on[1] - self.flash_on[0]) if len(self.flash_on) > 1 else float("nan")
        else:
            d["flash_late_ms"] = float("nan")
            d["flash_dur_ms_actual"] = float("nan")
            d["flash_soa_ms_actual"] = float("nan")
        fr = self.frames_in_window
        ints = [b - a for a, b in zip(fr[:-1], fr[1:])]
        d["max_frame_interval_ms"] = max(ints) if ints else float("nan")
        d["n_dropped_frames"] = sum(max(0, int(round(i / P)) - 1) for i in ints if i > C.DROPPED_FRAME_FACTOR * P)
        # décalage estimé son−image pour le premier événement (négatif : son en avance)
        if self.nb > 0:
            ref = self.flash_on[0] if self.flash_on else self.T_draw
            d["av_offset_est_ms"] = self.T_draw - ref
        else:
            d["av_offset_est_ms"] = float("nan")
        offset_after, _ = self.audio.clock_offset()
        d["audio_clock_drift_ms"] = offset_after - self.offset_at_plan
        out_lat, base_lat = self.audio.latencies()
        d["output_latency_ms"], d["base_latency_ms"] = out_lat, base_lat
        d["audio_sample_rate"] = self.audio.sample_rate
        d["tab_hidden"] = int(self.exp.hidden_count > self.hidden_at_start or document.visibilityState != "visible")
        d["fullscreen"] = int(not is_null(document.fullscreenElement))
        d["prompt_visible_ts"] = self.prompt_ts + C.DISPLAY_LATENCY_FRAMES * P
        if not self.fut.done():
            self.fut.set_result(d)

    async def run(self):
        """Lance l'essai et attend sa fin."""
        self.exp.frames.run(self.on_frame)
        return await self.fut
