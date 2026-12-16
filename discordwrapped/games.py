def game_key(name):
    return " ".join(name.split())[:160].casefold()


def game_mode(settings, name):
    value = settings.get("game_modes", {}).get(game_key(name))
    return "sp" if value in {"sp", "solo"} else "mp"


def game_details(settings, name):
    return settings.get("game_details", {}).get(game_key(name), {})


def game_title(settings, name):
    return game_details(settings, name).get("name") or name
