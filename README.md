L'illusion flash-son
===================

- Page d'accueil : <https://dior278.github.io/flash-son-illusion/>
- Dépôt GitHub : <https://github.com/Dior278/flash-son-illusion>
- Rapport d'analyse : <https://dior278.github.io/flash-son-illusion/analysis/analysis.html>

Ce projet est une réplication en ligne de l'expérience de Shams, Kamitani & Shimojo (2000), [What you see is what you hear](https://doi.org/10.1038/35048669), *Nature*, 408, 788.

Dans l'expérience, le participant voit 1 ou 2 flashs très brefs, accompagnés de 0, 1 ou 2 bips. Il doit dire combien de flashs il a vus (touche 1 ou 2), en ignorant les bips. La question est : le son peut-il changer ce que l'on voit ? L'expérience est écrite en Python, exécutée dans le navigateur (Pyodide), et dure environ 5 minutes.

Un essai se déroule ainsi : croix de fixation, puis flash(s) et bip(s), puis la question « 1 ou 2 flashs ? », et on enregistre la réponse et le temps de réponse.

**Table des matières**

- [Les stimuli](#les-stimuli)
- [La liste des essais](#la-liste-des-essais)
- [Lancer l'expérience](#lancer-lexpérience)
- [Analyser les résultats](#analyser-les-résultats)

## Les stimuli

Le flash est un disque blanc sur fond noir (17 ms). Le bip est un son de 3 500 Hz (7 ms). Tous les paramètres sont dans [`experiment/config.py`](experiment/config.py).

Chaque participant fait 58 essais, dans un ordre aléatoire :

| Condition | Description | Essais |
|---|---|---|
| 1F0B, 1F1B, 1F2B | 1 flash avec 0, 1 ou 2 bips (bips espacés de 57 ms) | 3 × 8 |
| 2F0B, 2F1B, 2F2B | 2 flashs (espacés de 50 ms) avec 0, 1 ou 2 bips | 3 × 8 |
| 1F2B_gap200 | 1 flash et 2 bips espacés de 200 ms | 6 |
| 2F0B_catch | 2 flashs bien séparés (150 ms), sans bip : contrôle d'attention | 4 |

Avant les 58 essais, il y a un test d'écoute et 3 essais d'entraînement.

## La liste des essais

Le plan de l'expérience est écrit dans un fichier CSV, créé par un script :

    python scripts/create_trial_list.py

Le fichier [`experiment/trials.csv`](experiment/trials.csv) a une ligne par essai :

    block,part,condition,n_flashes,n_beeps,beep_soa_ms,flash_soa_ms,is_catch
    main,core,1F2B,1,2,57,0,0

## Lancer l'expérience

Il faut Python 3 et un navigateur (Chrome, Edge ou Firefox). L'expérience ne demande aucune installation.

    git clone https://github.com/Dior278/flash-son-illusion.git
    cd flash-son-illusion
    python -m http.server 8000

Puis ouvrir <http://localhost:8000> dans le navigateur. Deux options : `?short=1` (version courte, 8 essais) et `?debug=1` (mesures de timing).

Pour que rien ne soit envoyé sur Internet, mettre `APPS_SCRIPT_URL = ""` dans `experiment/config.py`. À la fin, le participant peut télécharger ses données (un fichier CSV).

Les données brutes de nos participants ne sont pas publiées sur GitHub (dossier `data/raw/`, ignoré par git). Le script `python scripts/anonymize_data.py` en fait un fichier anonyme, [`data/processed/trials_anon.csv`](data/processed/trials_anon.csv), qui est utilisé pour l'analyse.

## Analyser les résultats

Les modules Python nécessaires sont dans [`requirements.txt`](requirements.txt) :

    pip install -r requirements.txt
    jupyter notebook analysis/analysis.ipynb

Le notebook [`analysis/analysis.ipynb`](analysis/analysis.ipynb) est aussi lisible directement sur le [rapport en ligne](https://dior278.github.io/flash-son-illusion/analysis/analysis.html). Il précise les critères d'exclusion (fixés à l'avance : Bluetooth, écran trop lent, contrôles d'attention ratés, etc.). 24 participants ont été enregistrés, dont 18 ont des données analysables.

Nombre moyen de flashs perçus en fonction du nombre de bips (un trait pour 1 flash présenté, un trait pour 2 flashs ; barres d'erreur : erreur standard) :

![](analysis/figures/flashs_percus.png)

Temps de réponse moyen et pourcentage de réponses « 2 flashs » dans les 4 conditions, pour chaque participant :

![](analysis/figures/moyennes.png)

Résultats (tests de Student appariés, 18 participants) :

| Question | Résultat | p |
|---|---|---|
| Fission : 1 flash, 2 bips ou aucun | « 2 flashs » dans 54 % des essais contre 3 % | < 0,001 |
| Fusion : 2 flashs, 1 bip ou aucun | « 1 flash » dans 89 % des essais contre 72 % | 0,004 |
| Fission, bips à 57 ms ou à 200 ms | 54 % contre 12 % | < 0,001 |
| Temps de réponse, 1F0B contre 1F2B | 546 ms contre 925 ms | < 0,001 |
| Temps de réponse, 2F0B contre 2F2B | 659 ms contre 766 ms | 0,038 |
| Temps de réponse, 1F0B contre 2F0B | 546 ms contre 659 ms | 0,045 |
| Temps de réponse, 1F2B contre 2F2B | 925 ms contre 766 ms | 0,016 |

Conclusion : le son change ce que l'on voit. Un flash avec 2 bips (fission) est perçu comme 2 flashs une fois sur deux, mais presque plus lorsque les bips sont espacés de 200 ms. Deux flashs avec 1 bip (fusion) sont plus souvent perçus comme un seul. Les participants sont aussi plus lents lorsque le son et l'image ne sont pas d'accord. Pour les temps de réponse, avec 4 tests, seule la première différence reste significative après correction.

Des notes plus détaillées (technique, données, mise en ligne) sont dans le dossier [`docs/`](docs/).

---
Licence MIT. Cours « Approches expérimentales de la cognition » (HSS, École polytechnique, C. Pallier).
