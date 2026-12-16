ZONE = "Europe/Brussels"
BUCKET = 15 * 60
MAX_PENDING = 30_000
CATEGORIES = ("voice", "gaming", "text", "reactions")
DEFAULTS = {
    "enabled": False,
    "timezone": ZONE,
    "language": "en",
    "categories": dict.fromkeys(CATEGORIES, True),
    "ignored_channels": [],
    "ignored_roles": [],
    "ignored_games": ["discord", "spotify", "visual studio code", "vscode", "youtube"],
    "aliases": {},
    "game_modes": {},
    "game_details": {},
    "theme": "midnight",
    "night": [0, 6],
    "checkpoint": 60,
    "retention": 0,
    "visibility": "private",
    "consent": "optout",
    "awards": {},
    "humor": True,
    "schedule": {
        "enabled": False, "channel": 0, "role": 0, "personal": False,
        "times": {"week": "09:00", "month": "09:00", "year": "12:00"},
    },
}
THEMES = {
    "midnight": ("#15152b", "#282644", "#d0ff82", "#f7f5ff", "#c5bddf"),
    "neon": ("#180923", "#371447", "#ff8ed4", "#fff4fb", "#e7bbf0"),
    "retro": ("#332323", "#502e2d", "#ffc27d", "#fff3de", "#f5d1b3"),
    "minimal": ("#eae8df", "#f9f7ef", "#205c52", "#1a302c", "#40534e"),
    "ocean": ("#071e31", "#12344c", "#70f1db", "#f1fbff", "#b4d7ed"),
    "chaos": ("#351546", "#562661", "#f7fa75", "#fff2ff", "#f0bfec"),
}
