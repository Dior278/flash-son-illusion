"""Paramètres de l'expérience « Illusion flash-son » (Shams, Kamitani & Shimojo, 2000).

Lu par l'expérience (via Pyodide) et par les scripts du dossier scripts/.
"""

EXPERIMENT_NAME = "flash-son-illusion"
EXPERIMENT_VERSION = "2.0.0"

# Stimuli visuels, en fractions de la hauteur d'écran (Flanagan et al., 2025).
BACKGROUND_COLOR = "#000000"     # Shams et al., 2000
DISK_COLOR = "#FFFFFF"
FIXATION_COLOR = "#B0B0B0"
DISK_DIAMETER_H = 0.10           # environ 2° à 57 cm sur un écran 14"
DISK_Y_OFFSET_H = 0.25           # environ 5° sous la fixation
FIXATION_SIZE_H = 0.025

FLASH_DURATION_MS = 17           # 1 image à 60 Hz (Shams et al., 2002)
FLASH_SOA_MS = 50                # Shams et al., 2000
CATCH_FLASH_SOA_MS = 150         # contrôle d'attention : deux flashs bien séparés

# Stimuli auditifs
BEEP_FREQ_HZ = 3500              # Shams et al., 2002
BEEP_DURATION_MS = 7             # Shams et al., 2002
BEEP_RAMP_MS = 1                 # rampe cosinus : évite les clics en début et fin de bip
BEEP_GAIN = 0.5
CORE_BEEP_SOA_MS = 57            # Shams et al., 2000

# Condition 1 flash + 2 bips avec un SOA de 200 ms (au lieu de 57 ms).
GAP_BEEP_SOA_MS = 200

# Plan expérimental (58 essais principaux)
REPS_CORE = {          # (n_flashes, n_beeps) : nombre de répétitions
    (1, 0): 8,
    (1, 1): 8,
    (1, 2): 8,         # fission (Shams et al., 2000)
    (2, 0): 8,
    (2, 1): 8,         # fusion (Andersen, Tiippana & Sams, 2004)
    (2, 2): 8,
}
REPS_GAP = 6           # 1 flash + 2 bips, SOA = 200 ms
REPS_CATCH = 4         # 2 flashs à 150 ms, sans son

PRACTICE_TRIALS = [    # (n_flashes, n_beeps, beep_soa_ms, flash_soa_ms)
    (1, 0, 0, 0),
    (2, 0, 0, FLASH_SOA_MS),
    (2, 2, CORE_BEEP_SOA_MS, FLASH_SOA_MS),
]
AUDIO_CHECK_TRIALS = [  # (n_beeps, beep_soa_ms), sans flash
    (2, CORE_BEEP_SOA_MS), (1, 0), (2, CORE_BEEP_SOA_MS),
]
MAX_SAME_CONDITION_IN_A_ROW = 3

# L'intégration audio-visuelle varie avec l'âge (Setti et al., 2011 ; McGovern et al., 2014).
AGE_BRACKETS = [("18-21", "18–21 ans"), ("22-25", "22–25 ans"), ("26-35", "26–35 ans"), ("36+", "36 ans et +")]
# Le Bluetooth ajoute typiquement 100–300 ms de latence : critère d'exclusion.
AUDIO_DEVICES = [("wired", "Casque ou écouteurs filaires"), ("speakers", "Haut-parleurs"),
                 ("bluetooth", "Bluetooth (AirPods…)")]

# Déroulement d'un essai
ITI_MIN_MS = 700       # fixation seule, durée tirée uniformément entre min et max
ITI_MAX_MS = 1100
AUDIO_LEAD_MS = 250    # le son est programmé dans l'horloge Web Audio avant le flash
POST_STIM_MS = 300     # écran noir après le stimulus, avant la question
RESPONSE_KEYS = {"Digit1": 1, "Numpad1": 1, "Digit2": 2, "Numpad2": 2}  # codes physiques, identiques en QWERTY et AZERTY

# Une image dessinée au timestamp rAF t est typiquement affichée à t + N périodes.
# N = 1 par défaut ; à calibrer avec timing-check.html (photodiode et microphone).
DISPLAY_LATENCY_FRAMES = 1

# Diagnostics enregistrés ; les exclusions sont appliquées dans le notebook.
DROPPED_FRAME_FACTOR = 1.5   # intervalle > 1,5 période : image considérée comme perdue
REFRESH_ESTIMATE_FRAMES = 120

# Envoi vers Google Apps Script (tools/google_apps_script.gs).
# Laisser APPS_SCRIPT_URL vide désactive l'envoi ; le téléchargement CSV reste disponible.
APPS_SCRIPT_URL = "https://script.google.com/macros/s/AKfycbzIqniiY6nsk2GHrFk-aI83w0wplFrhWN3yvnbYtzoD-RtkIEaXiRtWzkjFdalZHL2auw/exec"

# Jeton optionnel, à recopier identiquement dans le script Apps Script.
# Comme le dépôt est public, ce jeton n'est qu'un filtre, pas une authentification.
SHARED_TOKEN = ""

UPLOAD_RETRY_DELAYS_S = [0, 1, 2, 4]   # délais entre tentatives d'envoi, en secondes
UPLOAD_TIMEOUT_S = 15
UPLOAD_MAX_BYTES = 200_000            # même plafond que le script serveur

# Colonnes du CSV (une ligne par essai), dans l'ordre.
CSV_COLUMNS = [
    # identification / session
    "participant_id", "session_id", "experiment_version", "timestamp_iso",
    # essai
    "block", "trial_in_block", "trial_global", "condition", "n_flashes", "n_beeps",
    "beep_soa_ms", "flash_soa_ms_target", "is_catch", "part",
    # réponse
    "response", "correct", "rt_ms",
    # diagnostics de timing (mesurés par le navigateur)
    "refresh_hz", "frame_ms", "flash_frames", "flash_dur_ms_actual", "flash_soa_ms_actual",
    "flash_late_ms", "max_frame_interval_ms", "n_dropped_frames",
    "audio_lead_ms", "audio_scheduled_late", "av_offset_est_ms", "audio_clock_drift_ms",
    "output_latency_ms", "base_latency_ms", "audio_sample_rate", "audio_mapping",
    "tab_hidden", "fullscreen",
    # informations participant / matériel (répétées sur chaque ligne)
    "age_bracket", "audio_device",
    "audio_check_score", "user_agent", "screen_w", "screen_h", "device_pixel_ratio",
    "random_seed", "aborted",
]
