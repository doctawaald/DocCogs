from dataclasses import dataclass


@dataclass(frozen=True)
class Award:
    key: str
    en: str
    nl: str
    threshold: float
    metric: object
    requirement: str
    minimum: float
    unit: str


def count(key, scale=1):
    return lambda c, _: c[key] / scale


def ratio(part, total):
    return lambda c, _: 100 * c[part] / max(1, c[total])


AWARDS = (
    Award("night", "The Night Shift", "De Nachtploeg", 55, ratio("night_voice", "voice"), "voice", 7200, "%"),
    Award("furniture", "The Furniture", "Het Meubilair", 40, count("voice", 3600), "voice", 3600, "h"),
    Award("ghost", "The Ghost", "Het Spook", 8,
          lambda c, _: c["voice"] / 3600 if c["messages"] <= 10 else 0, "voice", 3600, "h"),
    Award("podcaster", "The Podcaster", "De Podcaster", 4, count("voice_longest", 3600),
          "voice_sessions", 2, "h"),
    Award("silent", "The Silent One", "De Stille", 65, ratio("self_mute", "voice"), "voice", 7200, "%"),
    Award("social", "The Social Butterfly", "De Sociale Vlinder", 12, count("companions"),
          "voice", 3600, ""),
    Award("solo", "The Lone Wolf", "De Eenzame Wolf", 70, ratio("alone", "voice"), "voice", 7200, "%"),
    Award("hopper", "The Game Hopper", "De Gamehopper", 8, count("games"), "gaming", 3600, ""),
    Award("afk", "The AFK Royalty", "De AFK-adel", 50, ratio("afk", "voice"), "voice", 7200, "%"),
    Award("keyboard", "The Keyboard Warrior", "De Toetsenbordridder", 300, count("messages"),
          "message_days", 3, ""),
    Award("regular", "The Regular", "De Vaste Gast", 60,
          lambda c, _: max(c["voice"], c["gaming"]) / 3600, "voice_sessions", 0, "h"),
    Award("duo", "The Dynamic Duo", "Het Dynamische Duo", 15,
          lambda _, s: max(s.companions.values(), default=0) / 3600, "voice", 3600, "h"),
    Award("door", "The Revolving Door", "De Draaideur", 25,
          lambda c, _: c["visits"] if c["voice"] / max(1, c["visits"]) < 600 else 0,
          "voice_sessions", 3, ""),
    Award("streamer", "The Streamer", "De Streamer", 4, count("stream", 3600), "voice", 3600, "h"),
)
SERVER_AWARDS = {
    "voice": ("Voice Champion", "Spraakkampioen"),
    "night_voice": ("Night Owl", "Nachtuil"),
    "messages": ("Chat Champion", "Chatkampioen"),
    "gaming": ("Gaming Champion", "Gamekampioen"),
    "afk": ("AFK Champion", "AFK-kampioen"),
    "companions": ("Social Butterfly", "Sociale Vlinder"),
    "stream": ("Top Streamer", "Topstreamer"),
}
CRITERIA = {
    "night": ("Share of voice time at night", "Aandeel spraaktijd in de nacht"),
    "furniture": ("Total time in voice", "Totale spraaktijd"),
    "ghost": ("Voice time with at most 10 messages", "Spraaktijd bij maximaal 10 berichten"),
    "podcaster": ("Longest continuous voice connection", "Langste ononderbroken spraakverbinding"),
    "silent": ("Share of voice time self-muted", "Aandeel zelf gedempte spraaktijd"),
    "social": ("Unique voice companions", "Unieke spraakgenoten"),
    "solo": ("Share of voice time spent alone", "Aandeel spraaktijd alleen"),
    "hopper": ("Unique observed games", "Unieke waargenomen games"),
    "afk": ("Share of voice time in the AFK channel", "Aandeel spraaktijd in het AFK-kanaal"),
    "keyboard": ("Messages sent", "Verzonden berichten"),
    "regular": ("Time in the most-used category (voice or gaming)", "Tijd in de grootste categorie (spraak of gaming)"),
    "duo": ("Voice time with one companion", "Spraaktijd met één spraakgenoot"),
    "door": ("Voice visits averaging under 10 minutes", "Spraakbezoeken van gemiddeld minder dan 10 minuten"),
    "streamer": ("Streaming time in voice", "Gestreamde spraaktijd"),
}


def classify(summary, settings, language, *, text_available=True):
    matches = []
    counts = summary.counts
    for award in AWARDS:
        options = settings.get(award.key, {})
        if options.get("disabled") or (award.key == "ghost" and not text_available):
            continue
        if counts[award.requirement] < options.get("minimum", award.minimum):
            continue
        measured = award.metric(counts, summary)
        threshold = options.get("threshold", award.threshold)
        if measured >= threshold:
            title = options.get("name") or (award.nl if language == "nl" else award.en)
            description = CRITERIA[award.key][language == "nl"]
            unit = f" {award.unit}" if award.unit else ""
            criterion = options.get("description") or f"{description} · {measured:g}{unit} ≥ {threshold:g}{unit}"
            matches.append((measured / threshold, award.key, title, criterion))
    matches.sort(key=lambda result: (-result[0], result[1]))
    return [(title, reason) for _, _, title, reason in matches[:4]]
