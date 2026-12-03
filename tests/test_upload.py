#! /usr/bin/env python
"""Teste l'envoi automatique des données avec un faux serveur local (tests/mock_upload_server.py).

Pour chaque mode du faux serveur, une session courte (?short=1) est jouée dans Chrome headless
avec une copie temporaire du projet dont APPS_SCRIPT_URL pointe vers le faux serveur. On vérifie :
  * le corps de la requête (JSON : v, token, session_id, csv ; en-tête CSV ; Content-Type text/plain),
  * l'absence de requête préalable CORS (OPTIONS),
  * les nouvelles tentatives, le repli no-cors, le bouton « Télécharger mes données (CSV) » (toujours visible),
  * le serveur retiré (404 / page HTML), l'URL vide, et le renvoi discret à la visite suivante.
Usage : python tests/test_upload.py [--out DOSSIER]
"""
import argparse
import json
import os
import re
import shutil
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.join(HERE, "..")
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(ROOT, "experiment"))
import config as C  # noqa: E402
from mock_upload_server import MockUpload  # noqa: E402
from test_headless import BLOCKED, project_copy, serve, launch, run_session, check_csv  # noqa: E402

failures = []


def expect(cond, msg):
    print(("  ✔ " if cond else "  ✘ ") + msg)
    if not cond:
        failures.append(msg)


def save_download(page, folder):
    with page.expect_download() as dl:
        page.click("#dl")
    path = os.path.join(folder, dl.value.suggested_filename)
    dl.value.save_as(path)
    text = open(path, encoding="utf-8").read()
    return text, dl.value.suggested_filename


def check_body(req, label):
    body = json.loads(req["body"])
    expect(set(body) == {"v", "token", "session_id", "csv"}, f"{label} : champs JSON v/token/session_id/csv")
    expect(req["headers"].get("Content-Type", "").startswith("text/plain"), f"{label} : Content-Type text/plain")
    rows = check_csv(body["csv"])
    expect(body["csv"].split("\n")[0] == ",".join(C.CSV_COLUMNS), f"{label} : en-tête CSV attendu")
    expect(all(r["session_id"] == body["session_id"] for r in rows), f"{label} : session_id cohérent")
    expect(re.fullmatch(r"\d{8}-\d{6}-[a-z0-9]{4}", body["session_id"]) is not None, f"{label} : format session_id")
    expect(len(req["body"].encode()) < C.UPLOAD_MAX_BYTES, f"{label} : taille {len(req['body'])} o < {C.UPLOAD_MAX_BYTES}")
    return body


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=os.path.join(ROOT, "tests", "output_upload"))
    args = ap.parse_args()
    os.makedirs(args.out, exist_ok=True)
    from playwright.sync_api import sync_playwright

    mock = MockUpload()
    tmp, proj = project_copy(mock.url, "test-token")
    web = serve(proj)
    url = f"http://127.0.0.1:{web.server_address[1]}/index.html?short=1&debug=1"

    with sync_playwright() as p:
        browser = launch(p)
        ctx = browser.new_context(viewport={"width": 1280, "height": 800}, accept_downloads=True)

        def reqs_for(reqs, csv_text):
            sid = check_csv(csv_text)[0]["session_id"]
            out = []
            for q in reqs:
                try:
                    if json.loads(q["body"]).get("session_id") == sid:
                        out.append(q)
                except Exception:
                    pass
            return out

        def session(mode, label):
            mock.mode = mode
            n0 = len(mock.requests)
            r = run_session(ctx, url)
            reqs = mock.requests[n0:]
            mine = reqs_for(reqs, r["csv"]) if r["csv"] else reqs
            print(f"\n[{label}] mode={mode} statut={r['upload']} requêtes={len(reqs)} "
                  f"(cette session : {len(mine)}) bouton={r['dl_visible']} "
                  f"texte final : {r['end_text'].splitlines()[-1] if r['end_text'] else ''}")
            expect(not r["errors"], f"{label} : pas d'erreur JS")
            expect(all(q["method"] == "POST" for q in reqs), f"{label} : aucune requête OPTIONS (pas de preflight)")
            return r, reqs, mine

        def expect_download(r, label, folder=args.out):
            expect(r["dl_visible"], f"{label} : bouton de téléchargement visible")
            expect("Télécharger mes données (CSV)" in r["end_text"], f"{label} : libellé du bouton")
            text, name = save_download(r["page"], folder)
            expect(text == r["csv"], f"{label} : CSV téléchargé = CSV de la session")
            expect(name.endswith(".csv") and name.startswith("flashson_"), f"{label} : nom de fichier {name}")
            return text

        r, reqs, mine = session("ok", "succès")
        expect(r["upload"] == "confirmed" and len(reqs) == 1, "succès : 1 requête, envoi confirmé")
        body = check_body(reqs[0], "succès")
        expect(body["token"] == "test-token", "succès : jeton transmis")
        expect(body["csv"] == r["csv"], "succès : CSV envoyé = CSV de la session")
        expect("Réponses envoyées" in r["end_text"], "succès : message d'envoi")
        expect_download(r, "succès")
        r["page"].close()

        mock.flaky_count = 0
        r, reqs, mine = session("flaky", "serveur instable")
        expect(r["upload"] == "confirmed" and len(reqs) == 3, "instable : 2 échecs HTTP 500 puis succès (3 requêtes)")
        expect(len({q["body"] for q in reqs}) == 1, "instable : corps identique à chaque tentative")
        r["page"].close()

        r, reqs, mine = session("nocors", "réponse sans CORS")
        expect(r["upload"] == "unconfirmed" and len(reqs) == len(C.UPLOAD_RETRY_DELAYS_S) + 1,
               f"sans CORS : {len(C.UPLOAD_RETRY_DELAYS_S)} essais + 1 repli no-cors, statut « non confirmé »")
        expect("n'a pas fonctionné" in r["end_text"], "sans CORS : message calme, envoi non confirmé")
        expect_download(r, "sans CORS")
        r["page"].close()

        r, reqs, mine = session("reject", "refus du serveur")
        expect(r["upload"] == "rejected" and len(reqs) == 1, "refus : pas de nouvelle tentative")
        expect("n'a pas fonctionné" in r["end_text"], "refus : message calme")
        expect_download(r, "refus")
        r["page"].close()

        r, reqs, mine = session("down", "serveur injoignable")
        expect(r["upload"] == "failed" and len(reqs) == len(C.UPLOAD_RETRY_DELAYS_S) + 1, "injoignable : toutes les tentatives échouent")
        expect("n'a pas fonctionné" in r["end_text"] and "Merci" in r["end_text"], "injoignable : message calme, résultats affichés")
        down_csv = expect_download(r, "injoignable")
        down_sid = check_csv(down_csv)[0]["session_id"]
        r["page"].close()

        r, reqs, mine = session("notfound", "serveur 404")
        expect(r["upload"] == "failed" and len(mine) == 1, "404 : une seule requête pour cette session, pas de boucle")
        expect("n'a pas fonctionné" in r["end_text"] and "Merci" in r["end_text"], "404 : message calme, résultats affichés")
        expect_download(r, "404")
        r["page"].close()

        r, reqs, mine = session("html", "page HTML d'erreur")
        expect(r["upload"] == "failed" and len(mine) == 1, "HTML : une seule requête pour cette session, pas de boucle")
        expect("n'a pas fonctionné" in r["end_text"] and "Merci" in r["end_text"], "HTML : message calme, résultats affichés")
        expect_download(r, "HTML")
        r["page"].close()

        # visite suivante : la session restée en attente doit être renvoyée discrètement
        mock.mode = "ok"
        n0 = len(mock.requests)
        page = ctx.new_page()
        page.goto(url)
        page.wait_for_function("document.body.dataset.phase === 'welcome'", timeout=120000)
        page.wait_for_timeout(4000)
        sids = [json.loads(q["body"])["session_id"] for q in mock.requests[n0:]]
        expect(down_sid in sids, "visite suivante : la session non envoyée est renvoyée automatiquement")
        status = page.evaluate(f"localStorage.getItem('{C.EXPERIMENT_NAME}:{down_sid}:status')")
        expect(status == "confirmed", "visite suivante : session marquée comme envoyée")
        page.close()
        # garder un corps réel pour le test du script Apps Script
        ok_body = [q for q in mock.requests if q["mode"] == "ok"][0]["body"]
        open(os.path.join(args.out, "sample_payload.json"), "w", encoding="utf-8").write(ok_body)

        # URL vide : aucun envoi, bouton de téléchargement seulement
        tmp2, proj2 = project_copy("")
        web2 = serve(proj2)
        url2 = f"http://127.0.0.1:{web2.server_address[1]}/index.html?short=1&debug=1"
        n0 = len(mock.requests)
        r = run_session(ctx, url2)
        expect(r["upload"] == "not_configured", "URL vide : statut not_configured")
        expect(len(mock.requests) == n0, "URL vide : aucune requête vers le faux serveur")
        expect("souhaite" in r["end_text"] and "n'a pas fonctionné" not in r["end_text"],
               "URL vide : message calme, sans échec d'envoi")
        expect("Merci" in r["end_text"], "URL vide : résultats affichés")
        expect_download(r, "URL vide")
        expect(not r["errors"] and not r["console_errors"], "URL vide : pas d'erreur JS")
        r["page"].close()
        web2.shutdown()
        shutil.rmtree(tmp2, ignore_errors=True)

        browser.close()
    web.shutdown(); mock.shutdown()
    shutil.rmtree(tmp, ignore_errors=True)
    expect(not BLOCKED, "aucune requête vers le vrai Apps Script")
    print("\nRÉSULTAT :", "OK" if not failures else f"ÉCHEC ({len(failures)})")
    sys.exit(1 if failures else 0)


if __name__ == "__main__":
    main()
