#! /usr/bin/env python
"""Test de bout en bout de l'expérience dans Chrome (mode headless).

Lance un serveur local, parcourt une session au clavier, puis vérifie le CSV produit.
Ce test ne mesure pas la synchronisation réelle son-image.

Usage : python tests/test_headless.py [--full] [--out DOSSIER]
Prérequis : pip install playwright, et Chrome ou `playwright install chromium`.
"""
import argparse
import csv
import functools
import http.server
import io
import os
import random
import re
import shutil
import socketserver
import sys
import tempfile
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, ".."))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(ROOT, "experiment"))
import config as C  # noqa: E402
from mock_upload_server import MockUpload  # noqa: E402

# Les requêtes vers le vrai Apps Script sont interceptées : cette liste doit rester vide.
BLOCKED = []


def project_copy(upload_url, token=""):
    """Copie temporaire du projet dont APPS_SCRIPT_URL pointe vers upload_url, jamais vers l'URL réelle."""
    tmp = tempfile.mkdtemp(prefix="flashson-test-")
    proj = os.path.join(tmp, "proj")
    shutil.copytree(ROOT, proj, ignore=shutil.ignore_patterns(".git", "tests", "data", "analysis", "__pycache__"))
    cfg = os.path.join(proj, "experiment", "config.py")
    txt = open(cfg, encoding="utf-8").read()
    txt = re.sub(r'(?m)^APPS_SCRIPT_URL = .*$', f'APPS_SCRIPT_URL = "{upload_url}"', txt)
    if token:
        txt = txt.replace('SHARED_TOKEN = ""', f'SHARED_TOKEN = "{token}"')
    open(cfg, "w", encoding="utf-8").write(txt)
    return tmp, proj


def serve(directory, port=0):
    """Démarre un serveur HTTP local servant le répertoire indiqué."""
    class Quiet(http.server.SimpleHTTPRequestHandler):
        def log_message(self, *a):
            pass
    socketserver.TCPServer.allow_reuse_address = True
    httpd = socketserver.TCPServer(("127.0.0.1", port), functools.partial(Quiet, directory=directory))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return httpd


def launch(p, headed=False):
    """Ouvre Chrome (ou Chromium) pour le test."""
    args = ["--autoplay-policy=no-user-gesture-required"]
    try:
        return p.chromium.launch(channel="chrome", headless=not headed, args=args)
    except Exception:
        return p.chromium.launch(headless=not headed, args=args)


def run_session(context, url, out=None, deadline_s=300, answers=("Digit1", "Digit2", "Numpad2"), seed=1):
    """Parcourt une session complète et retourne un dictionnaire de résultats."""
    page = context.new_page()

    def block_real_upload(route):
        """Annule toute requête destinée au vrai service Apps Script."""
        BLOCKED.append(route.request.url)
        route.abort()
    page.route(re.compile(r"^https?://script\.google(usercontent)?\.com/"), block_real_upload)
    errors, logs = [], []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.on("console", lambda m: logs.append(f"[{m.type}] {m.text}"))
    shot = (lambda name: page.screenshot(path=os.path.join(out, name))) if out else (lambda name: None)
    t0 = time.time()
    page.goto(url)
    phase = lambda: page.evaluate("document.body.dataset.phase")
    wait_phase = lambda ph, t=60000: page.wait_for_function(f"document.body.dataset.phase === '{ph}'", timeout=t)
    wait_phase("welcome", 120000)
    load_s = time.time() - t0
    shot("01_welcome.png")
    page.check("#consent"); page.check("#epilepsy"); page.click("#go")
    wait_phase("age"); shot("02_age.png"); page.click("#age-1")
    wait_phase("audio_device"); shot("03_audio.png"); page.click("#dev-1")
    wait_phase("setup"); shot("04_setup.png"); page.click("#go")
    wait_phase("soundcheck"); page.click("#play"); time.sleep(0.3); shot("05_soundcheck.png"); page.click("#ok")
    rng = random.Random(seed)
    n_keys, shots = 0, set()
    end = time.time() + deadline_s
    while time.time() < end:
        ph = phase()
        if ph in ("refresh_warning", "audiocheck_warning"):
            shot(f"warn_{ph}.png")
            page.click("#go")
            page.wait_for_function(f"document.body.dataset.phase !== '{ph}'")
            continue
        if ph in ("end", "done", "error"):
            break
        waiting = page.evaluate("document.body.dataset.waiting || ''")
        if not waiting:
            time.sleep(0.03)
            continue
        if "Space" in waiting:
            if ph not in shots:
                shot(f"06_{ph}.png"); shots.add(ph)
            page.keyboard.press("Space")
        elif "Digit1" in waiting:
            if ph + "_prompt" not in shots:
                shot(f"07_{ph}_prompt.png"); shots.add(ph + "_prompt")
            page.keyboard.press(rng.choice(answers))
            n_keys += 1
        time.sleep(0.03)
    page.wait_for_function("['done', 'error'].includes(document.body.dataset.phase)", timeout=90000)
    shot("08_end.png")
    res = dict(page=page, phase=phase(), csv=page.evaluate("window.flashson_csv || ''"),
               upload=page.evaluate("document.body.dataset.upload || ''"),
               dl_visible=page.evaluate("(() => { const b = document.getElementById('dl'); return !!b && b.style.display !== 'none'; })()"),
               end_text=page.inner_text("#ui"), n_keys=n_keys, load_s=load_s, duration_s=time.time() - t0,
               errors=errors, console_errors=[l for l in logs if l.startswith("[error]")], logs=logs)
    return res


def check_csv(text):
    """Vérifie la structure du CSV de session et en retourne les lignes."""
    rows = list(csv.DictReader(io.StringIO(text)))
    assert rows, "CSV vide"
    assert list(rows[0].keys()) == C.CSV_COLUMNS, "colonnes inattendues"
    assert len({r["session_id"] for r in rows}) == 1
    return rows


def main():
    """Lance une session de test et affiche le résultat des vérifications."""
    ap = argparse.ArgumentParser()
    ap.add_argument("--full", action="store_true", help="tous les essais (sinon 1 par condition)")
    ap.add_argument("--out", default=os.path.join(ROOT, "tests", "output"))
    ap.add_argument("--headed", action="store_true")
    args = ap.parse_args()
    os.makedirs(args.out, exist_ok=True)
    from playwright.sync_api import sync_playwright

    mock = MockUpload()
    tmp, proj = project_copy(mock.url)
    httpd = serve(proj)
    url = f"http://127.0.0.1:{httpd.server_address[1]}/index.html?debug=1" + ("" if args.full else "&short=1")
    with sync_playwright() as p:
        browser = launch(p, args.headed)
        ctx = browser.new_context(viewport={"width": 1280, "height": 800}, accept_downloads=True)
        r = run_session(ctx, url, args.out, deadline_s=900 if args.full else 300)
        down_match = False
        if r["dl_visible"] and r["csv"]:
            with r["page"].expect_download() as dl:
                r["page"].click("#dl")
            dpath = os.path.join(args.out, dl.value.suggested_filename)
            dl.value.save_as(dpath)
            down_txt = open(dpath, encoding="utf-8").read()
            check_csv(down_txt)
            down_match = down_txt == r["csv"]
        browser.close()
    httpd.shutdown(); mock.shutdown()
    shutil.rmtree(tmp, ignore_errors=True)
    with open(os.path.join(args.out, "console.log"), "w") as f:
        f.write("\n".join(r["logs"] + r["errors"]))
    path = os.path.join(args.out, "session.csv")
    open(path, "w").write(r["csv"])
    print(f"Chargement : {r['load_s']:.1f} s ; phase finale : {r['phase']} ; touches : {r['n_keys']} ; "
          f"durée totale : {r['duration_s']:.0f} s")
    rows = check_csv(r["csv"])
    blocks = {}
    for row in rows:
        blocks[row["block"]] = blocks.get(row["block"], 0) + 1
    print("Essais par bloc :", blocks)
    main_rows = [x for x in rows if x["block"] == "main"]

    def stat(col):
        vals = [float(x[col]) for x in main_rows if x[col] not in ("", "nan")]
        return (round(min(vals), 2), round(sum(vals) / len(vals), 2), round(max(vals), 2)) if vals else None
    for col in ("refresh_hz", "flash_late_ms", "flash_dur_ms_actual", "flash_soa_ms_actual", "max_frame_interval_ms",
                "n_dropped_frames", "audio_lead_ms", "av_offset_est_ms", "audio_clock_drift_ms", "rt_ms"):
        print(f"  {col:24s} min/moy/max = {stat(col)}")
    print("  audio_mapping :", sorted({x['audio_mapping'] for x in rows}))
    print("Envoi :", r["upload"], "; bouton de téléchargement visible :", r["dl_visible"],
          "; CSV téléchargé identique :", down_match)
    print("Écran final :", r["end_text"].replace("\n", " | "))
    print("Erreurs JS :", r["errors"] or "aucune", "; erreurs console :", r["console_errors"] or "aucune")
    print("Requêtes vers le vrai Apps Script :", len(BLOCKED), "(envoi simulé vers un faux serveur local :", len(mock.requests), "requête(s))")
    ok = (r["phase"] == "done" and not r["errors"] and not r["console_errors"] and not BLOCKED
          and r["dl_visible"] and down_match and "Télécharger mes données (CSV)" in r["end_text"])
    print("RÉSULTAT :", "OK" if ok else "ÉCHEC")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
