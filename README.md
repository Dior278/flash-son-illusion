L'illusion flash-son
===================

- Page d'accueil : <https://dior278.github.io/flash-son-illusion/>
- Dépôt GitHub : <https://github.com/Dior278/flash-son-illusion>
- Rapport d'analyse : <https://dior278.github.io/flash-son-illusion/analysis/analysis.html>

Ce projet est une réplication en ligne de l'expérience de Shams, Kamitani & Shimojo (2000), [What you see is what you hear](https://doi.org/10.1038/35048669), *Nature*, 408, 788.

Dans l'expérience, le participant voit 1 ou 2 flashs très brefs, accompagnés de 0, 1 ou 2 bips. Il doit dire combien de flashs il a vus (touche 1 ou 2), en ignorant les bips. La question est : le son peut-il changer ce que l'on voit ? L'expérience est écrite en Python et tourne directement dans le navigateur grâce à Pyodide. Elle dure environ 5 minutes.

Chaque essai se passe ainsi : une croix apparaît au centre de l'écran, puis viennent le ou les flashs et les bips, puis la question « 1 ou 2 flashs ? ». On enregistre la réponse et le temps mis pour répondre.

**Table des matières**

- [Les stimuli](#les-stimuli)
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

## Lancer l'expérience

Pour lancer l'expérience sur son ordinateur, il faut seulement Python 3, un navigateur (Chrome, Edge ou Firefox) et une connexion Internet. Il n'y a rien d'autre à installer : le navigateur télécharge tout seul ce dont il a besoin.

    git clone https://github.com/Dior278/flash-son-illusion.git
    cd flash-son-illusion
    python -m http.server 8000

Il suffit ensuite d'ouvrir <http://localhost:8000> dans le navigateur. On peut ajouter `?short=1` à l'adresse pour une version courte (8 essais), ou `?debug=1` pour afficher les mesures de temps.

Pour tester sans rien envoyer sur Internet, il faut mettre `APPS_SCRIPT_URL = ""` dans `experiment/config.py`. À la fin, le participant peut aussi télécharger ses propres données (un fichier CSV).

Les données brutes des participants ne sont pas publiées sur GitHub : elles restent dans le dossier `data/raw/`, que git ignore. Le script `python scripts/anonymize_data.py` retire les informations personnelles et crée le fichier [`data/processed/trials_anon.csv`](data/processed/trials_anon.csv), utilisé pour l'analyse.

## Analyser les résultats

Pour refaire l'analyse, il faut d'abord installer les modules Python listés dans [`requirements.txt`](requirements.txt), puis ouvrir le notebook :

    pip install -r requirements.txt
    jupyter notebook analysis/analysis.ipynb

On peut aussi lire le notebook [`analysis/analysis.ipynb`](analysis/analysis.ipynb) sans rien installer, sur le [rapport en ligne](https://dior278.github.io/flash-son-illusion/analysis/analysis.html). Il explique quels participants ont été écartés et pourquoi, avec des règles fixées avant l'analyse (casque Bluetooth, écran trop lent, contrôles d'attention ratés, etc.). 24 participants ont passé l'expérience, et 18 ont des données utilisables.

Nombre moyen de flashs vus selon le nombre de bips. Une courbe correspond à 1 flash montré, l'autre à 2 flashs. Les petites barres verticales montrent l'incertitude sur chaque moyenne (erreur standard) :

![](analysis/figures/flashs_percus.png)

Pour chaque participant, temps de réponse moyen et pourcentage de réponses « 2 flashs » dans les 4 conditions :

![](analysis/figures/moyennes.png)

Résultats sur les 18 participants. Le test utilisé (test de Student apparié) compare chaque participant à lui-même d'une condition à l'autre. Plus p est petit, plus on est sûr que la différence n'est pas due au hasard ; en général, on la considère comme réelle quand p est inférieur à 0,05 :

| Question | Résultat | p |
|---|---|---|
| Fission : 1 flash avec 2 bips, ou sans bip | « 2 flashs » dans 54 % des essais contre 3 % | < 0,001 |
| Fusion : 2 flashs avec 1 bip, ou sans bip | « 1 flash » dans 89 % des essais contre 72 % | 0,004 |
| Fission : bips espacés de 57 ms ou de 200 ms | 54 % contre 12 % | < 0,001 |
| Temps de réponse : 1 flash sans bip, ou avec 2 bips | 546 ms contre 925 ms | < 0,001 |
| Temps de réponse : 2 flashs sans bip, ou avec 2 bips | 659 ms contre 766 ms | 0,038 |
| Temps de réponse : 1 flash ou 2 flashs, sans bip | 546 ms contre 659 ms | 0,045 |
| Temps de réponse : 1 flash ou 2 flashs, avec 2 bips | 925 ms contre 766 ms | 0,016 |

Conclusion : le son change ce que l'on voit. Quand 1 flash est accompagné de 2 bips, on voit 2 flashs une fois sur deux. Si les 2 bips sont plus éloignés (200 ms), l'illusion disparaît presque. Quand 2 flashs sont accompagnés d'1 bip, on les voit plus souvent comme un seul. Pour les temps de réponse, seule une différence est vraiment sûre : avec 1 flash, les participants répondent plus lentement quand il y a 2 bips. Les autres différences sont trop faibles pour être certaines, car avec 4 comparaisons on demande un seuil plus strict (p inférieur à 0,0125).

Des notes plus détaillées (technique, données, mise en ligne) sont dans le dossier [`docs/`](docs/).

---
Licence MIT. Cours « Approches expérimentales de la cognition » (HSS, École polytechnique, C. Pallier).
