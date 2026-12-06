"""Déroulement de l'expérience flash-son : écrans, blocs d'essais, enregistrement et envoi des données.

Référence : Shams, L., Kamitani, Y. & Shimojo, S. (2000). What you see is what
you hear. Nature, 408, 788. https://doi.org/10.1038/35048669
"""
import asyncio
import csv
import gc
import io
import json
import random
import re
import statistics

import js
from js import document, window
from pyodide.ffi import create_proxy, create_once_callable, to_js

import config as C
from browser import (PARAMS, DEBUG, Stage, FrameLoop, Keyboard, Audio, is_null, js_obj, log,
                     set_phase, esc, now_iso, fmt, loop)
from stimulus import StimTrial


SAFE_ALPHABET = "abcdefghjkmnpqrstuvwxyz23456789"


def clean_cell(v):
    """Normalise une valeur CSV : lettres, chiffres et . _ : ; / ( ) + - espace uniquement."""
    if isinstance(v, float):
        v = fmt(v)
    return re.sub(r"[^A-Za-z0-9 ._:;/()+\-]", " ", str(v))


def choice_buttons(prefix, pairs):
    """Construit le HTML des boutons de choix."""
    return "".join(f'<button class="choice" id="{prefix}-{i}">{esc(lab)}</button>' for i, (_, lab) in enumerate(pairs))


class Experiment:
    """Session complète : consentement, essais, sauvegarde et envoi des réponses."""

    def __init__(self, trials_csv_text):
        """Charge la liste d'essais et initialise l'état de la session."""
        self.stage = Stage()
        self.frames = FrameLoop()
        self.keys = Keyboard()
        self.audio = None
        self.rows = []
        self.info = {}
        self.frame_ms = 1000 / 60
        self.hidden_count = 0
        self.trial_global = 0
        self.aborted = 0
        self.session_id = self._make_session_id()
        # identifiant aléatoire : aucune donnée nominative n'est demandée
        self.participant_id = "P" + "".join(random.choice(SAFE_ALPHABET.upper()) for _ in range(6))
        self.seed = int(js.Math.floor(js.Math.random() * 2 ** 31))
        self.rng = random.Random(self.seed)
        self.trials = list(csv.DictReader(io.StringIO(trials_csv_text)))
        for t in self.trials:
            for k in ("n_flashes", "n_beeps", "beep_soa_ms", "flash_soa_ms", "is_catch"):
                t[k] = int(t[k])
        self._vis_proxy = create_proxy(self._on_visibility)
        document.addEventListener("visibilitychange", self._vis_proxy)
        self.storage_key = f"{C.EXPERIMENT_NAME}:{self.session_id}"

    @staticmethod
    def _make_session_id():
        """Construit un identifiant de session horodaté, unique pour le fichier CSV."""
        d = js.Date.new()
        stamp = f"{d.getFullYear():04d}{d.getMonth() + 1:02d}{d.getDate():02d}-{d.getHours():02d}{d.getMinutes():02d}{d.getSeconds():02d}"
        return stamp + "-" + "".join(random.choice(SAFE_ALPHABET) for _ in range(4))

    def _on_visibility(self, *args):
        """Compte les passages de l'onglet en arrière-plan."""
        if document.visibilityState != "visible":
            self.hidden_count += 1

    async def click(self, ids, before=None):
        """Attend le clic sur l'un des boutons indiqués et en retourne l'identifiant."""
        fut = loop().create_future()
        proxies = []
        for bid in ids:
            node = document.getElementById(bid)

            def handler(ev, bid=bid):
                if before is not None and before(bid) is False:
                    return
                if not fut.done():
                    fut.set_result(bid)
            p = create_proxy(handler)
            proxies.append((node, p))
            node.addEventListener("click", p)
        res = await fut
        for node, p in proxies:
            try:
                node.removeEventListener("click", p)
            except Exception:
                pass
            p.destroy()
        return res

    async def choose(self, title, pairs, prefix, extra=""):
        """Affiche une question à choix et retourne la valeur sélectionnée."""
        self.stage.show_html(f'<div class="card"><h2>{title}</h2>{extra}<div class="choices">{choice_buttons(prefix, pairs)}</div></div>')
        bid = await self.click([f"{prefix}-{i}" for i in range(len(pairs))])
        return pairs[int(bid.rsplit("-", 1)[1])][0]

    async def screen_welcome(self):
        """Affiche l'écran d'accueil et recueille le consentement."""
        set_phase("welcome")
        self.stage.show_html("""
        <div class="card">
          <h1>Le flash et le son</h1>
          <p class="lead">Un petit jeu de perception : compte des flashs.<br>
             ≈ 4 minutes, sur ordinateur, avec du son.</p>
          <label class="check"><input type="checkbox" id="consent"> J'ai 18 ans ou plus et j'accepte de participer.
             Mes réponses sont <b>anonymes</b> (ni nom, ni e-mail).</label>
          <label class="check"><input type="checkbox" id="epilepsy"> Je ne suis pas sujet·te à l'épilepsie photosensible
             (il y a de brefs flashs).</label>
          <p class="error" id="err"></p>
          <button id="go" class="primary">Commencer</button>
          <p class="small">Projet de cours de sciences cognitives (École polytechnique). Tu peux arrêter à tout moment avec Échap.</p>
        </div>""")

        def check(_):
            if not document.getElementById("consent").checked or not document.getElementById("epilepsy").checked:
                document.getElementById("err").textContent = "Coche les deux cases pour participer."
                return False
            return True
        await self.click(["go"], before=check)

    async def screen_info(self):
        """Recueille la tranche d'âge et le type de matériel audio."""
        set_phase("age")
        self.info["age_bracket"] = await self.choose("Ton âge ?", C.AGE_BRACKETS, "age")
        set_phase("audio_device")
        dev = await self.choose("Tu écoutes le son avec…", C.AUDIO_DEVICES, "dev")
        if dev == "bluetooth":
            set_phase("bluetooth")
            dev = await self.choose(
                "Le Bluetooth retarde le son",
                [("wired", "Je passe en filaire"), ("speakers", "Je passe aux haut-parleurs"), ("bluetooth", "Je reste en Bluetooth")],
                "bt", extra="<p class='lead'>L'illusion risque de disparaître. Si tu peux, change.</p>")
        self.info["audio_device"] = dev

    async def unlock_audio(self, button_id):
        """Crée le contexte audio et demande le plein écran pendant le geste de l'utilisateur."""
        def unlock(_):
            self.audio = Audio()
            self.audio.resume()
            try:
                el = document.documentElement
                if hasattr(el, "requestFullscreen"):
                    el.requestFullscreen()
                elif hasattr(el, "webkitRequestFullscreen"):
                    el.webkitRequestFullscreen()
            except Exception:
                pass
            return True
        await self.click([button_id], before=unlock)
        await asyncio.sleep(0.6)  # laisser le plein écran se mettre en place avant le redimensionnement
        self.stage.resize()

    async def screen_setup(self):
        """Affiche les consignes d'installation, puis débloque l'audio et le plein écran."""
        set_phase("setup")
        self.stage.show_html("""
        <div class="card">
          <h2>Installe-toi</h2>
          <ul class="big">
            <li>Endroit calme</li>
            <li>À une longueur de bras de l'écran</li>
            <li>Volume vers 70–80 %</li>
          </ul>
          <button id="go" class="primary">Plein écran et son</button>
        </div>""")
        await self.unlock_audio("go")

    async def screen_sound_check(self):
        """Propose d'écouter des bips pour régler le volume avant les essais."""
        set_phase("soundcheck")
        self.stage.show_html("""
        <div class="card">
          <h2>Règle le volume</h2>
          <p class="lead">Les bips doivent être nets, pas désagréables.</p>
          <button id="play">▶ Écouter</button>
          <p class="small" id="hint"></p>
          <button id="ok" class="primary">C'est bon</button>
          <button id="none" class="link">Je n'entends rien</button>
        </div>""")

        def play(_):
            self.audio.resume()
            t0 = float(self.audio.ctx.currentTime) + 0.1
            for i in range(6):
                self.audio.schedule(self.audio.beep, t0 + i * 0.35)
            return False
        play_node = document.getElementById("play")
        play_proxy = create_proxy(play)
        play_node.addEventListener("click", play_proxy)
        while (await self.click(["ok", "none"])) != "ok":
            document.getElementById("hint").textContent = ("Vérifie le volume, la sortie audio et que l'onglet n'est pas en sourdine, "
                                                           "puis réécoute.")
        play_node.removeEventListener("click", play_proxy)
        play_proxy.destroy()

    async def estimate_refresh(self):
        """Estime la période de rafraîchissement de l'écran à partir d'une série d'images."""
        set_phase("refresh")
        self.stage.hide_html()
        self.stage.clear(fixation=False)
        self.stage.text(["Préparation…"], size_frac=0.035, color="#888")
        stamps = []
        fut = loop().create_future()

        def h(ts):
            stamps.append(ts)
            if len(stamps) >= C.REFRESH_ESTIMATE_FRAMES:
                fut.set_result(True)
                return False
            return True
        self.frames.run(h)
        await fut
        ints = sorted(b - a for a, b in zip(stamps[:-1], stamps[1:]))
        med = statistics.median(ints)
        self.frame_ms = med
        self.refresh_info = dict(refresh_hz=1000 / med, frame_ms=med,
                                 frame_sd=statistics.pstdev(ints),
                                 frac_irregular=sum(abs(i - med) > 0.25 * med for i in ints) / len(ints))
        log("refresh", self.refresh_info)

    async def message(self, phase, html, after="pour continuer"):
        """Affiche un écran d'instruction et attend l'appui sur la barre d'espace."""
        set_phase(phase)
        self.stage.show_html(f'<div class="card">{html}<p class="key"><span class="kbd">Espace</span> {after}</p></div>')
        await self.keys.wait(["Space"])

    def add_row(self, block, idx, t, response, rt, diag):
        """Enregistre un essai dans le tableau de la session et en fait une copie locale."""
        self.trial_global += 1
        nf, nb = t["n_flashes"], t["n_beeps"]
        expected = nf if not block.startswith("audiocheck") else nb
        row = dict(
            participant_id=self.participant_id, session_id=self.session_id,
            experiment_version=C.EXPERIMENT_VERSION, timestamp_iso=now_iso(),
            block=block, trial_in_block=idx, trial_global=self.trial_global,
            condition=t["condition"], n_flashes=nf, n_beeps=nb,
            beep_soa_ms=t["beep_soa_ms"], flash_soa_ms_target=t["flash_soa_ms"], is_catch=t["is_catch"], part=t["part"],
            response=response if response is not None else "",
            correct=int(response == expected) if response is not None else "",
            rt_ms=rt,
            age_bracket=self.info.get("age_bracket", ""), audio_device=self.info.get("audio_device", ""),
            audio_check_score=self.info.get("audio_check_score", ""),
            user_agent=str(window.navigator.userAgent), screen_w=int(window.screen.width), screen_h=int(window.screen.height),
            device_pixel_ratio=float(window.devicePixelRatio or 1), random_seed=self.seed, aborted=0,
        )
        for k in ("refresh_hz", "frame_ms", "flash_frames", "flash_dur_ms_actual", "flash_soa_ms_actual", "flash_late_ms",
                  "max_frame_interval_ms", "n_dropped_frames", "audio_lead_ms", "audio_scheduled_late",
                  "av_offset_est_ms", "audio_clock_drift_ms", "output_latency_ms", "base_latency_ms",
                  "audio_sample_rate", "audio_mapping", "tab_hidden", "fullscreen"):
            row[k] = diag.get(k, "")
        self.rows.append(row)
        self.backup()
        if DEBUG:
            dbg = document.getElementById("debug")
            if not is_null(dbg):
                dbg.textContent = (f"{block} #{idx} {t['condition']} resp={response} rt={fmt(rt, 0)} | "
                                   f"{fmt(diag.get('refresh_hz'), 1)} Hz, retard flash {fmt(diag.get('flash_late_ms'), 1)} ms, "
                                   f"images perdues {diag.get('n_dropped_frames')}, avance son {fmt(diag.get('audio_lead_ms'), 0)} ms, "
                                   f"{diag.get('audio_mapping')}")

    async def run_block(self, block, trials, feedback=False, progress=False, pause_every=None, question="flashs"):
        """Enchaîne les essais d'un bloc et enregistre les réponses."""
        set_phase(block)
        self.stage.hide_html()
        n = len(trials)
        prompt = ["Combien de " + ("BIPS ?" if question == "bips" else "FLASHS ?"), "1   ou   2"]
        for i, t in enumerate(trials, start=1):
            if progress:
                self.stage.progress = (i - 1) / n
            iti = self.rng.uniform(C.ITI_MIN_MS, C.ITI_MAX_MS)
            while True:
                gc.disable()  # évite une pause du ramasse-miettes pendant le stimulus
                trial = StimTrial(self, t["n_flashes"], t["n_beeps"], t["beep_soa_ms"], t["flash_soa_ms"], iti, prompt)
                diag = await trial.run()
                gc.enable()
                gc.collect()
                code, ts = await self.keys.wait(list(C.RESPONSE_KEYS) + ["Escape"])
                if code != "Escape":
                    break
                if await self.confirm_quit():
                    self.aborted = 1
                    return False
                self.stage.hide_html()
            response = C.RESPONSE_KEYS[code]
            self.add_row(block, i, t, response, ts - diag["prompt_visible_ts"], diag)
            if feedback:
                expected = t["n_flashes"]
                self.stage.clear(fixation=False)
                if response == expected:
                    self.stage.text(["Exact !"], color="#7CFC9A")
                else:
                    self.stage.text([f"Raté : il y avait {expected} flash{'s' if expected > 1 else ''}"], color="#FF9B7C")
                await asyncio.sleep(1.0)
            if pause_every and i % pause_every == 0 and i < n:
                set_phase("pause")
                pct = int(round(100 * i / n))
                self.stage.show_html(f"""<div class="card"><h2>Pause</h2>
                    <div class="bar"><div style="width:{pct}%"></div></div>
                    <p class="lead">La moitié est faite.</p>
                    <p class="key"><span class="kbd">Espace</span> pour continuer</p></div>""")
                await self.keys.wait(["Space"])
                set_phase(block)
                self.stage.hide_html()
        self.stage.progress = None
        return True

    async def confirm_quit(self):
        """Propose d'interrompre l'expérience après un appui sur Échap."""
        set_phase("confirm_quit")
        self.stage.show_html("""<div class="card"><h2>Arrêter ?</h2>
            <p class="lead">Tes réponses déjà données seront gardées.</p>
            <button id="quit">Arrêter</button> <button id="cont" class="primary">Continuer</button></div>""")
        return (await self.click(["quit", "cont"])) == "quit"

    def csv_text(self):
        """Sérialise la session au format CSV."""
        lines = [",".join(C.CSV_COLUMNS)]
        for r in self.rows:
            lines.append(",".join(clean_cell(r.get(k, "")) for k in C.CSV_COLUMNS))
        return "\n".join(lines) + "\n"

    def backup(self):
        """Enregistre une copie de la session dans le stockage local du navigateur."""
        try:
            window.localStorage.setItem(self.storage_key, self.csv_text())
        except Exception as e:
            log("backup failed", e)

    @staticmethod
    def download(text, filename):
        """Déclenche le téléchargement d'un fichier CSV dans le navigateur."""
        blob = js.Blob.new(to_js([text]), js_obj({"type": "text/csv;charset=utf-8"}))
        url = js.URL.createObjectURL(blob)
        a = document.createElement("a")
        a.href = url
        a.download = filename
        document.body.appendChild(a)
        a.click()
        a.remove()

    @staticmethod
    async def _fetch(body, no_cors=False):
        """Envoie le corps de la requête vers l'URL Apps Script, avec délai d'abandon."""
        ctrl = js.AbortController.new()
        timer = js.setTimeout(create_once_callable(lambda: ctrl.abort()), int(C.UPLOAD_TIMEOUT_S * 1000))
        opts = {"method": "POST", "body": body, "redirect": "follow", "signal": ctrl.signal,
                # text/plain : requête simple, sans prévol CORS
                "headers": js_obj({"Content-Type": "text/plain;charset=utf-8"})}
        if no_cors:
            opts["mode"] = "no-cors"
        try:
            return await js.fetch(C.APPS_SCRIPT_URL, js_obj(opts))
        finally:
            js.clearTimeout(timer)

    async def upload_csv(self, session_id, text):
        """Envoie le CSV vers Apps Script et retourne confirmed, unconfirmed, rejected, failed ou not_configured."""
        if not C.APPS_SCRIPT_URL:
            return "not_configured"
        body = json.dumps({"v": 2, "token": C.SHARED_TOKEN, "session_id": session_id, "csv": text})
        if len(body.encode("utf-8")) > C.UPLOAD_MAX_BYTES:
            return "rejected"
        network_error = False
        for delay in C.UPLOAD_RETRY_DELAYS_S:
            if delay:
                await asyncio.sleep(delay)
            try:
                resp = await self._fetch(body)
            except Exception as e:
                log("upload network/CORS error", e)
                network_error = True
                continue
            status = int(resp.status)
            if not resp.ok:
                log("upload HTTP", status)
                if 400 <= status < 500 and status not in (408, 429):
                    return "failed"
                continue
            try:
                answer = (await resp.json()).to_py()
            except Exception:
                return "failed"
            if answer.get("ok"):
                return "confirmed"
            log("upload rejected", answer)
            return "rejected"
        if network_error:   # dernier essai en mode no-cors si les réponses CORS sont illisibles
            try:
                await self._fetch(body, no_cors=True)
                return "unconfirmed"
            except Exception as e:
                log("upload no-cors error", e)
        return "failed"

    def mark(self, key, status):
        """Mémorise le statut d'envoi d'une session dans le stockage local."""
        try:
            window.localStorage.setItem(key + ":status", status)
        except Exception:
            pass

    async def retry_pending(self):
        """Relance l'envoi des sessions non transmises encore présentes dans le navigateur."""
        try:
            await self._retry_pending()
        except Exception as e:
            js.console.warn("retry_pending: " + repr(e))

    async def _retry_pending(self):
        """Parcourt le stockage local et renvoie les sessions en attente."""
        if not C.APPS_SCRIPT_URL:
            return
        try:
            ls = window.localStorage
            keys = [str(ls.key(i)) for i in range(int(ls.length))]
        except Exception:
            return
        for k in keys:
            if not k.startswith(C.EXPERIMENT_NAME + ":") or k.endswith(":status") or k == self.storage_key:
                continue
            if not is_null(window.localStorage.getItem(k + ":status")):
                continue
            text = window.localStorage.getItem(k)
            if is_null(text) or not str(text):
                continue
            status = await self.upload_csv(k.split(":", 1)[1], str(text))
            log("pending", k, status)
            if status in ("confirmed", "unconfirmed", "rejected"):
                self.mark(k, status)

    def count(self, cond, resp):
        """Compte, dans le bloc principal, les essais d'une condition ayant une réponse donnée."""
        sel = [r for r in self.rows if r["block"] == "main" and r["condition"] == cond]
        return sum(r["response"] == resp for r in sel), len(sel)

    def result_sentences(self):
        """Rédige le court bilan présenté au participant à la fin de la session."""
        x, y = self.count("1F2B", 2)
        base, nb = self.count("1F0B", 2)
        fx, fy = self.count("2F1B", 1)
        if y == 0:
            return ["L'expérience a été interrompue avant la fin."]
        out = [f"Avec 1 seul flash et 2 bips, tu as vu 2 flashs {x} fois sur {y}."]
        fission = x / y - (base / nb if nb else 0) >= 0.25
        if fission:
            out[0] += " Ton cerveau a laissé le son modifier ce que tu voyais."
        else:
            out[0] += " Chez toi, le son a peu changé ce que tu voyais."
        if fy:
            s = f"Avec 2 flashs et 1 seul bip, tu n'as vu qu'un flash {fx} fois sur {fy}"
            if fx / fy >= 0.3:
                s += " : là aussi, le son a pris le dessus." if fission else " : là, le son a pris le dessus."
            else:
                s += " : dans ce sens-là, tes yeux ont mieux résisté." if fission else " : là aussi, tes yeux ont résisté."
            out.append(s)
        return out

    async def screen_end(self, error=None):
        """Affiche le bilan, propose le téléchargement du CSV et tente l'envoi automatique."""
        set_phase("end")
        try:
            if not is_null(document.fullscreenElement):
                document.exitFullscreen()
        except Exception:
            pass
        for r in self.rows:
            r["aborted"] = self.aborted or (1 if error else 0)
            r["audio_check_score"] = self.info.get("audio_check_score", "")
        self.backup()
        text = self.csv_text()
        js.window.flashson_csv = text  # exposé pour les tests automatiques
        if error:
            lines = ["Une erreur est survenue. Merci quand même !"]
        else:
            lines = self.result_sentences()
        paras = "".join(f'<p class="lead">{esc(l)}</p>' for l in lines)
        sending = "Envoi de tes réponses…" if C.APPS_SCRIPT_URL and self.rows else ""
        self.stage.show_html(f"""
        <div class="card">
          <h1>Merci !</h1>
          {paras}
          <p class="tiny" id="upl">{sending}</p>
          <p><button id="dl">Télécharger mes données (CSV)</button></p>
        </div>""")
        dl = document.getElementById("dl")
        if not self.rows:
            dl.style.display = "none"
            set_phase("done")
            return
        fname = f"flashson_{self.session_id}.csv"
        dl.addEventListener("click", create_proxy(lambda ev: self.download(self.csv_text(), fname)))
        status = await self.upload_csv(self.session_id, text)
        document.body.dataset.upload = status
        upl = document.getElementById("upl")
        if status == "confirmed":
            upl.textContent = "Réponses envoyées. Tu peux aussi les télécharger."
            self.mark(self.storage_key, status)
        elif status == "not_configured":
            upl.textContent = "Tu peux télécharger tes données si tu le souhaites."
        else:
            upl.textContent = "L'envoi automatique n'a pas fonctionné. Tu peux télécharger tes données."
            if status in ("unconfirmed", "rejected"):
                self.mark(self.storage_key, status)
        set_phase("done")

    def shuffled_main(self):
        """Mélange les essais principaux en limitant les répétitions consécutives d'une condition."""
        main = [t for t in self.trials if t["block"] == "main"]
        for _ in range(2000):   # repioche l'ordre tant que la limite de répétitions n'est pas respectée
            self.rng.shuffle(main)
            run, worst = 1, 1
            for a, b in zip(main[:-1], main[1:]):
                run = run + 1 if a["condition"] == b["condition"] else 1
                worst = max(worst, run)
            if worst <= C.MAX_SAME_CONDITION_IN_A_ROW:
                break
        if PARAMS.get("short") == "1":
            seen, short = set(), []
            for t in main:
                if t["condition"] not in seen:
                    seen.add(t["condition"])
                    short.append(t)
            return short
        return main

    async def run(self):
        """Enchaîne les écrans et les blocs d'essais d'une session."""
        if C.APPS_SCRIPT_URL:   # conserver une référence : asyncio ne retient les tâches que faiblement
            self._pending_task = asyncio.ensure_future(self.retry_pending())
        await self.screen_welcome()
        await self.screen_info()
        await self.screen_setup()
        await self.screen_sound_check()
        await self.estimate_refresh()
        if self.refresh_info["refresh_hz"] < 50 or self.refresh_info["frac_irregular"] > 0.2:
            set_phase("refresh_warning")
            self.stage.show_html("""<div class="card"><h2>Affichage saccadé</h2>
                <p class="lead">Ferme les autres onglets et branche ton ordinateur.</p>
                <button id="retry" class="primary">Réessayer</button> <button id="go">Continuer</button></div>""")
            if await self.click(["retry", "go"]) == "retry":
                await self.estimate_refresh()
        ac = [t for t in self.trials if t["block"] == "audiocheck"]
        await self.message("audiocheck_instructions",
                           "<h2>Test d'écoute</h2><p class='lead'>1 ou 2 bips ?<br>Réponds avec la touche "
                           "<span class='kbd'>1</span> ou <span class='kbd'>2</span>.</p>", "pour commencer")
        attempt, scores = 1, []
        while True:
            self.rng.shuffle(ac)
            block = "audiocheck" if attempt == 1 else "audiocheck2"
            if not await self.run_block(block, ac, question="bips"):
                return await self.screen_end()
            rows_ac = [r for r in self.rows if r["block"] == block]
            score = sum(r["correct"] == 1 for r in rows_ac)
            scores.append(f"{score}/{len(rows_ac)}")
            self.info["audio_check_score"] = ";".join(scores)
            if score == len(rows_ac) or attempt == 2:
                break
            set_phase("audiocheck_warning")
            self.stage.show_html(f"""<div class="card"><h2>Test d'écoute : {score}/{len(rows_ac)}</h2>
                <p class="lead">Vérifie le volume et ton casque.</p>
                <button id="retry" class="primary">Refaire</button> <button id="go">Continuer</button></div>""")
            if await self.click(["retry", "go"]) == "go":
                break
            attempt += 1
        await self.message("instructions", """<h2>Ta mission</h2>
            <div class="demo"><div class="cross">+</div><div class="dot"></div></div>
            <ul class="big"><li>Fixe la croix.</li><li>Compte les flashs du disque : <b>1 ou 2</b>.</li>
            <li><b>Ignore les bips.</b></li></ul>""", "pour t'entraîner (3 essais)")
        practice = [t for t in self.trials if t["block"] == "practice"]
        if not await self.run_block("practice", practice, feedback=True):
            return await self.screen_end()
        main = self.shuffled_main()
        await self.message("ready", "<h2>C'est parti !</h2><p class='lead'>Plus de correction.<br>"
                                    "Réponds selon ce que tu as <b>vu</b>.</p>", "pour commencer")
        await self.run_block("main", main, progress=True, pause_every=(len(main) + 1) // 2)
        await self.screen_end()

    async def run_timing_check(self):
        """Affiche un motif calibré son-image pour mesurer le décalage réel (photodiode et microphone)."""
        set_phase("timing_setup")
        self.stage.show_html("""<div class="card"><h2>Vérification du timing audio-visuel</h2>
          <p>Ce mode affiche un carré blanc en haut à gauche pendant ~100 ms et joue un son de 440 Hz de 100 ms,
             toutes les 500 ms, en utilisant exactement le même moteur que l'expérience.
             Placer une photodiode sur le carré et un micro (ou la sortie casque) sur un oscilloscope / une carte son
             permet de mesurer le décalage réel son-image (ex. Black Box ToolKit, ou un smartphone filmant à 240 im/s).</p>
          <p>Échap pour arrêter.</p><button id="go" class="primary">Démarrer (plein écran)</button></div>""")

        await self.unlock_audio("go")
        await self.estimate_refresh()
        set_phase("timing_run")
        P = self.frame_ms
        n_on = max(1, int(round(100 / P)))
        state = dict(next_plan=None, T=None, on=0, stop=False, late=[], drops=0, last=None)

        def h(ts):
            st = self.stage
            if state["last"] is not None and ts - state["last"] > 1.5 * P:
                state["drops"] += int(round((ts - state["last"]) / P)) - 1
            state["last"] = ts
            if state["next_plan"] is None:
                state["next_plan"] = ts
            if state["T"] is None and ts >= state["next_plan"]:
                state["T"] = ts + max(2, int(round(C.AUDIO_LEAD_MS / P))) * P
                off, _ = self.audio.clock_offset()
                self.audio.schedule(self.audio.timing_tone, (state["T"] + C.DISPLAY_LATENCY_FRAMES * P + off) / 1000)
            if state["T"] is not None and state["on"] == 0 and ts >= state["T"] - P / 2:
                st.clear(fixation=False)
                st.ctx.fillStyle = "#FFFFFF"
                st.ctx.fillRect(0, 0, st.H * 0.25, st.H * 0.25)
                state["late"].append(ts - state["T"])
                state["on"] = n_on
            elif state["on"] > 0:
                state["on"] -= 1
                if state["on"] == 0:
                    st.clear(fixation=False)
                    st.text([f"{1000 / P:.1f} Hz | cycles {len(state['late'])} | images perdues {state['drops']} | "
                             f"retard moyen du carré {statistics.mean(state['late']):.1f} ms | Échap pour arrêter"],
                            y_frac=0.9, size_frac=0.025, color="#777")
                    state["next_plan"] = state["T"] + 500 - C.AUDIO_LEAD_MS
                    state["T"] = None
            return not state["stop"]
        self.frames.run(h)
        await self.keys.wait(["Escape"])
        state["stop"] = True
        self.stage.show_html(f"""<div class="card"><h2>Fin de la vérification</h2>
            <p>{len(state['late'])} cycles, fréquence estimée {1000 / P:.2f} Hz, {state['drops']} images perdues.</p>
            <p>Recharger la page pour recommencer.</p></div>""")
        set_phase("done")


async def main():
    """Point d'entrée : lance l'expérience ou le mode de vérification du timing."""
    trials_text = open("trials.csv", encoding="utf-8").read()
    exp = Experiment(trials_text)
    js.window.flashson_exp_ready = True
    try:
        if PARAMS.get("mode") == "timing":
            await exp.run_timing_check()
        else:
            await exp.run()
    except Exception as e:
        js.console.error("Erreur : " + repr(e))
        if PARAMS.get("mode") != "timing":
            await exp.screen_end(error=e)
        set_phase("error")
        raise
