"""Settings: locations, thresholds, schedule.

Coordinates are rounded to ~1 km on purpose (public repo). That is finer than
any model grid (2-25 km) and about one radar pixel, so nothing is lost.
"""
from zoneinfo import ZoneInfo

TZ = ZoneInfo("Asia/Jerusalem")

# key -> (Hebrew name, lat, lon, region, elevation m)
LOCATIONS = {
    "home": ("בית - מרכז תל אביב", 32.08, 34.78, "dan", 20),
    "givatayim": ("גבעתיים", 32.07, 34.81, "dan", 60),
    "or_yehuda": ("אור יהודה", 32.03, 34.86, "dan", 40),
    "givat_shaul": ("ירושלים - גבעת שאול", 31.79, 35.19, "jlm", 800),
    "katamon": ("ירושלים - קטמון הישנה", 31.76, 35.21, "jlm", 770),
}
REGIONS = {"dan": "גוש דן", "jlm": "ירושלים"}

# ---- Radar (RainViewer tiles, zoom 7 is the maximum of the free API) ----
RADAR_ZOOM = 7
# Domain: ~170 km of sea west of Tel Aviv (showers arrive from the west at
# 30-60 km/h, so this covers the 2-hour nowcast) and east past Jerusalem.
RADAR_BOX = {"lat_min": 30.6, "lat_max": 33.8, "lon_min": 32.9, "lon_max": 36.3}
NOWCAST_STEPS = 12          # x 10 minutes = 2 hours
NOWCAST_RADIUS_KM = 3       # look around the point: a cell 2 km away is still "here"

# Rain rate categories (mm/h). Radar -> rate via Marshall-Palmer Z=200R^1.6.
RAIN_CLASSES = [            # (min mm/h, key, Hebrew)
    (0.0, "none", "יבש"),
    (0.2, "drizzle", "טפטוף"),
    (0.7, "light", "גשם קל"),
    (2.5, "moderate", "גשם"),
    (8.0, "heavy", "גשם חזק"),
    (25.0, "torrential", "גשם עז"),
]

# ---- Models (Open-Meteo) ----
DET_MODELS = {               # Open-Meteo id -> display name
    "ecmwf_ifs025": "ECMWF",
    "ecmwf_aifs025_single": "ECMWF-AI",
    "icon_seamless": "ICON",
    "gfs_seamless": "GFS",
    "ukmo_seamless": "UKMO",
    "meteofrance_seamless": "ARPEGE",
    "jma_seamless": "JMA",
}
ENS_MODELS = {"ecmwf_ifs025": "ECMWF ENS", "gfs025": "GEFS", "icon_global_eps": "ICON EPS"}
FORECAST_DAYS = 3

# ---- AI ----
AI_MODEL = "claude-opus-5-5"
AI_EFFORT = "medium"
AI_HOURS = (5, 11, 17, 21)   # local hours for the full analysis (roughly after new model runs)

# ---- Telegram ----
MORNING_HOUR = 6             # morning brief at ~06:30
MORNING_MINUTE = 30
EVENING_HOUR = 20            # "tomorrow" outlook at ~20:30
ALERT_LOOKAHEAD_MIN = 60     # warn when rain starts within this
ALERT_COOLDOWN_MIN = 45
