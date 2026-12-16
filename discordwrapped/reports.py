from collections import Counter
from dataclasses import dataclass
from datetime import date
from unicodedata import name as unicode_name

from .games import game_details, game_mode, game_title
from .localization import translator
from .personalities import SERVER_AWARDS, classify
from .renderer import Page
from .statistics import streaks
from .utils import hour_duration as duration

WEEKDAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
MONTHS = ("January", "February", "March", "April", "May", "June", "July", "August",
          "September", "October", "November", "December")
TIME_AWARDS = {"voice", "night_voice", "gaming", "afk", "stream"}
PERIODS = {
    "week": "This week", "previous-week": "Previous week", "month": "This month",
    "previous-month": "Previous month", "year": "This year",
    "previous-year": "Previous year", "alltime": "All time",
}


@dataclass
class Report:
    pages: list
    theme: str
    avatar: bytes | None = None

    @property
    def summary(self):
        return self.pages[-1]


def number(value):
    return f"{int(value):,}"


def coverage(period, started, t):
    last = max(period.start, min(period.now, period.end - 1))
    state = t("In progress" if period.incomplete else "Completed period")
    if not started or started > last:
        return f"{t('No tracking coverage')} · {period.zone.key} · {state}"
    first = min(last, max(started, period.start))
    return (f"{t('Tracking coverage')} · {period.local(first):%Y-%m-%d %H:%M} → "
            f"{period.local(last):%Y-%m-%d %H:%M} · {period.zone.key} · {state}")


def favorite(data, kind):
    values = [(value, -index) for (category, index), value in data.items() if category == kind]
    return -max(values)[1] if values else None


def activity_kind(summary):
    return next((kind for kind in ("voice", "gaming", "messages") if summary.counts[kind]), None)


def observation_page(stats, period, page, t, *, personal=False):
    rows = [(t(label), duration(stats.observation[key]) if stats.observation[key] else "—")
            for key, label in (("voice", "Voice"), ("gaming", "Gaming activity"),
                               ("text", "Messages"), ("reactions", "Reactions"))]
    if personal and stats.first_activity is not None:
        rows.append((t("First retained activity"),
                     period.local(stats.first_activity).strftime("%Y-%m-%d %H:%M")))
    subtitle = t("Time connected with collection and gateway intents enabled.") if stats.observation else (
        t("No measurement availability recorded for this period.")
    )
    return page("Measurement availability", subtitle=subtitle, rows=rows)


def games_page(summary, page, settings):
    return page("Top games", emoji="🎮", bars=[(game_title(settings, game), value, duration(value))
                                 for game, value in summary.games.most_common(5)])


def chat_page(stats, period, started, settings):
    t = translator(settings["language"])
    c = stats.counts
    title = "The chat was buzzing" if c["messages"] else "Still quiet in the chat"
    if c["messages"]:
        caption = "Messages sent"
    elif settings["categories"]["text"]:
        caption = "No messages counted for you in this period."
    else:
        caption = "Message collection is currently off."
    days = c["longest_streak"]
    return Page(coverage(period, started, t), t(title), number(c["messages"]), t(caption), rows=[
        (t("Reactions added"), number(c["reaction_add"])),
        (t("Reactions received"), number(c["reaction_receive"])),
        (t("Messaging days"), number(c["message_days"])),
        (t("Longest chat streak"), f"{number(days)} {t('day' if days == 1 else 'days')}"),
    ], emoji="💬", motif="chat")


def calendar_month(key, t):
    year, month = key.split("-")
    return f"{t(MONTHS[int(month) - 1])} {year}"


def highlights(stats, names, page, t, period, settings):
    cards = []
    if stats.replies:
        person = min(stats.replies, key=lambda member: (-stats.replies[member], member))
        if person in names:
            cards.append(page("Your chat sidekick", hero=names[person],
                              subtitle=t("Who you replied to most."),
                              rows=[(t("Observed replies sent"), number(stats.replies[person]))]))
    if stats.emojis:
        emoji = min(stats.emojis, key=lambda key: (-stats.emojis[key], key))
        identifier, _, name = emoji.partition(":")
        display = f":{name}:" if name and identifier.isdecimal() else emoji
        fallback = "" if display.startswith(":") else (
            " ".join(unicode_name(symbol, "")
                     for symbol in display if symbol not in "\u200d\ufe0e\ufe0f").strip().title()
        )
        cards.append(page("Your signature emoji", hero=display,
                          hero_fallback=fallback,
                          subtitle=t("The emoji you reacted with most."),
                          rows=[(t("Reactions added"), number(stats.emojis[emoji]))]))
    if stats.games:
        favorites = sorted(stats.games, key=lambda name: (-stats.games[name], name.casefold(), name))
        game = favorites[0]
        game_name = game_title(settings, game)
        cards.append(page("Just one more round", hero=game_name,
                          subtitle=game_details(settings, game).get("description") or t("Your most-played game."),
                          rows=[(t("Gaming time"), duration(stats.games[game]))]))
        for mode, title, caption in (("sp", "Solo adventures", "Your favorite solo game."),
                                     ("mp", "Multiplayer favorite", "Your favorite multiplayer game.")):
            picks = [name for name in favorites if game_mode(settings, name) == mode]
            if picks:
                cards.append(page(title, subtitle=t(caption), bars=[
                    (game_title(settings, name), stats.games[name], duration(stats.games[name]))
                    for name in picks[:5]
                ]))
        observed = stats.first_favorite_game
        if observed is None and game in stats.game_dates:
            observed = stats.game_dates[game][0]
        months = {key: value for (name, key), value in stats.game_months.items() if name == game}
        if observed is not None and months:
            peak = min(months, key=lambda key: (-months[key], key))
            cards.append(page("From first session to favorite", hero=game_name, rows=[
                (t("First time playing"), period.local(observed).strftime("%Y-%m-%d")),
                (t("Times you played"), number(stats.counts[f"game_sessions:{game}"])),
                (t("You played it most in"), f"{calendar_month(peak, t)} · {duration(months[peak])}"),
            ]))
        played = {date.fromisoformat(day) for (category, day), value in stats.days.items()
                  if category == "gaming" and value}
        if played:
            _, longest = streaks(played, max(played))
            cards.append(page("Never logged off", hero=number(longest),
                              subtitle=t("Your longest run of consecutive gaming days."),
                              rows=[(t("Gaming days"), number(len(played)))]))
    active_days = Counter(day[:7] for day in {date for (_, date), value in stats.days.items() if value})
    if active_days:
        month = min(active_days, key=lambda key: (-active_days[key], key))
        cards.append(page("Your busiest month", hero=calendar_month(month, t),
                          subtitle=t("Your month with the most active days."),
                          rows=[(t("Active days"), number(active_days[month]))]))
    if stats.companions:
        person = min(stats.companions, key=lambda member: (-stats.companions[member], member))
        if person in names:
            cards.append(page("Always in the same lobby", hero=names[person],
                              subtitle=t("Who shared the most voice time with you."),
                              rows=[(t("Shared voice time"), duration(stats.companions[person]))]))
    hour = favorite(stats.hours, activity_kind(stats))
    if hour is not None:
        cards.append(page("Your usual hour", hero=f"{hour:02}:00",
                          subtitle=t("The busiest hour for your main activity.")))
    if len(stats.emojis) > 1:
        cards.append(page("Your reaction top five", rows=[
            (f":{key.split(':', 1)[1]}:" if key.partition(":")[0].isdecimal() and ":" in key else key,
             number(value)) for key, value in sorted(stats.emojis.items(), key=lambda item: (-item[1], item[0]))[:5]
        ]))
    eligible = (stats.replies.keys() | stats.companions.keys()) & names.keys()
    if len(eligible) >= 2:
        voice_peak = max(max((stats.companions[key] for key in eligible), default=0), 1)
        reply_peak = max(max((stats.replies[key] for key in eligible), default=0), 1)
        squad = sorted(eligible, key=lambda key: (
            -(stats.companions[key] / voice_peak + stats.replies[key] / reply_peak), key
        ))[:3]
        cards.append(page("The regular crew", subtitle=t("Ranked by shared voice time and replies."), rows=[
            (names[key], f"{duration(stats.companions[key])} · {number(stats.replies[key])} {t('replies')}")
            for key in squad
        ]))
    return cards


def game_moment_pages(stats, page, t, period, settings):
    multi = {game: value for game, value in stats.multiplayer_overlap.items()
             if game_mode(settings, game) == "mp"}
    if not multi:
        return []
    ordered = sorted(multi, key=lambda game: (-multi[game], game.casefold(), game))
    game = min(multi, key=lambda key: (-stats.multiplayer_peaks[key], -multi[key],
                                      stats.multiplayer_peak_slots[key], key))
    moment = period.local(stats.multiplayer_peak_slots[game])
    month = t(MONTHS[moment.month - 1])
    if settings.get("language") == "nl":
        month = month.lower()
    when = (f"{t(WEEKDAYS[moment.weekday()])} {moment.day} {month} · "
            f"{t('around')} {moment:%H:%M}")
    return [
        page("The gang’s favorite games", subtitle=t("The games you kept coming back to together."),
             emoji="🎮", bars=[(game_title(settings, title), multi[title], duration(multi[title]))
                              for title in ordered[:5]]),
        page("Everyone showed up", hero=game_title(settings, game),
             subtitle=game_details(settings, game).get("description") or t("The gang was out in force."),
             emoji="🎉", motif="games",
             rows=[(t("Online at once"), number(stats.multiplayer_peaks[game])),
                   (t("When it happened"), when)]),
    ]


def trend_pages(summary, page, t):
    metric = activity_kind(summary)
    if metric is None:
        return []
    labels = [t(day) for day in WEEKDAYS]
    format_value = duration if metric != "messages" else number
    metric_label = t({"voice": "Voice", "gaming": "Gaming time", "messages": "Messages"}[metric])
    heat = [[summary.heat[metric, day, hour] for hour in range(24)] for day in range(7)]
    peak = favorite(summary.hours, metric)
    peak_day = favorite(summary.weekdays, metric)
    if peak is None or peak_day is None:
        return []
    weekly = [(week, value, format_value(value)) for (kind, week), value
              in sorted(summary.weeks.items()) if kind == metric][-12:]
    daily = [(day, value, format_value(value)) for (kind, day), value
             in sorted(summary.days.items()) if kind == metric][-12:]
    return [
        page("Activity heatmap", subtitle=metric_label, heat=(labels, heat),
             fallback=f"{t('Favorite hour')} · {peak:02}:00\n"
                      f"{t('Favorite weekday')} · {labels[peak_day]}"),
        page("Activity by hour", subtitle=metric_label,
             bars=[(f"{hour:02}:00", value, format_value(value)) for hour, value in
                   sorted(((hour, summary.hours[metric, hour]) for hour in range(24)),
                          key=lambda item: (-item[1], item[0]))[:12]]),
        page("Activity by weekday", subtitle=metric_label,
             bars=[(label, summary.weekdays[metric, day],
                    format_value(summary.weekdays[metric, day])) for day, label in enumerate(labels)]),
        page("Weekly activity", subtitle=metric_label, bars=weekly),
        page("Daily activity", subtitle=metric_label, bars=daily),
    ]


def personal(name, stats, period, settings, started, companion_names, channel_names, presence):
    t = translator(settings["language"])
    c = stats.counts
    heading = coverage(period, started, t)

    def page(title, **kwargs):
        return Page(heading, t(title), **kwargs)

    if not stats.members:
        empty = page("Wrapped", hero=name, subtitle=t("No activity was observed for this period."),
                     emoji="👋", motif="cover")
        pages = [empty, chat_page(stats, period, started, settings)]
        if stats.observation or stats.first_activity is not None:
            pages.append(observation_page(stats, period, page, t, personal=True))
        return pages
    pages = [page("Your Discord activity", hero=name, emoji="🎉", motif="cover", rows=[
        (t("Messages"), number(c["messages"])),
        (t("Connected"), duration(c["voice"])),
        (t("Gaming time"), duration(c["gaming"])),
    ]), chat_page(stats, period, started, settings)]
    if c["voice"]:
        pages.extend([
            page("Hanging out in voice", hero=duration(c["voice"]), subtitle=t("Connected"), emoji="🎙️",
                 motif="voice", rows=[
                (t("Active (with company and unmuted)"), duration(c["active"])),
                (t("Voice sessions"), number(c["voice_sessions"])),
                (t("Longest voice session"), duration(c["voice_longest"])),
                (t("Average voice session"), duration(c["voice_average"])),
                (t("Voice channel visits"), number(c["visits"])),
                (t("Joins / leaves / moves"), " / ".join(number(c[k]) for k in ("joins", "leaves", "moves"))),
            ]),
            page("Voice activity", rows=[(t(label), duration(c[key])) for key, label in (
                ("alone", "Alone"), ("together", "With company"), ("afk", "AFK channel"),
                ("self_mute", "Self-muted"), ("mute", "Server-muted"), ("self_deaf", "Self-deafened"),
                ("deaf", "Server-deafened"), ("stream", "Streaming"), ("camera", "Camera on"))]),
            page("Voice activity", subtitle=t("Connected"), bars=[
                (t("Alone"), c["alone"], duration(c["alone"])),
                (t("With company"), c["together"], duration(c["together"])),
            ]),
        ])
    if c["gaming"]:
        first = min(x[0] for x in stats.game_dates.values())
        last = max(x[1] for x in stats.game_dates.values())
        pages.extend([
            page("Game on", hero=duration(c["gaming"]), emoji="🎮", motif="games", rows=[
                (t("Gaming sessions"), number(c["gaming_sessions"])),
                (t("Unique games"), number(c["games"])),
                (t("Longest gaming session"), duration(c["gaming_longest"])),
                (t("Average gaming session"), duration(c["gaming_average"])),
                (t("Gaming while in voice"), duration(c["gaming_voice"])),
                (t("First seen"), f"{period.local(first):%Y-%m-%d}"),
                (t("Last seen"), f"{period.local(last):%Y-%m-%d}"),
            ]),
            games_page(stats, page, settings),
        ])
        pages.append(page("Top games", subtitle=t("First / last observed"), rows=[
            (game_title(settings, game), f"{period.local(stats.game_dates[game][0]):%Y-%m-%d} → "
                   f"{period.local(stats.game_dates[game][1]):%Y-%m-%d}")
            for game, _ in stats.games.most_common(5)
        ]))
    elif not presence:
        pages.append(page("Gaming activity", subtitle=t(
            "Gaming requires the Presence Intent and shared game activity."
        )))
    if stats.companions:
        people = [(companion_names[user], seconds, duration(seconds))
                  for user, seconds in stats.companions.most_common() if user in companion_names][:5]
        pages.append(page("Voice company", bars=people,
                          subtitle=f"{t('Voice companions')} · {number(c['companions'])}"))
    for kind, title in (("voice", "Voice activity"), ("visits", "Voice channel visits"),
                        ("messages", "Text and reactions")):
        channels = [(channel_names[key], value, duration(value) if kind == "voice" else number(value))
                    for key, value in stats.channels[kind].most_common() if key in channel_names][:5]
        if channels:
            pages.append(page("Top channels", subtitle=t(title), bars=channels))
    pages.extend(highlights(stats, companion_names, page, t, period, settings))
    pages.extend(game_moment_pages(stats, page, t, period, settings))
    labels = {"voice": "Voice", "gaming": "Gaming time", "messages": "Messages"}
    if stats.percentiles:
        pages.append(page("Where do you rank?", subtitle=t("Compared with participating active members."), rows=[
            (t(labels[key]), f"{t('Top')} {placement}% · {size} {t('participants')}")
            for key, (placement, size) in stats.percentiles.items()
        ]))
    if stats.previous_year:
        rows = []
        for key, (current, previous) in stats.previous_year.items():
            fmt = number if key == "messages" else duration
            sign = "+" if current >= previous else "−"
            rows.append((t(labels[key]), f"{fmt(current)} / {fmt(previous)} · {sign}{fmt(abs(current - previous))}"))
        pages.append(page("The year before", subtitle=t("This period compared with the same dates last year."), rows=rows))
    pages.extend(trend_pages(stats, page, t))
    pages.append(observation_page(stats, period, page, t, personal=True))
    start, end = settings["night"]
    pages.append(page("Nighttime activity", subtitle=f"{start:02}:00 → {end:02}:00 · {period.zone.key}",
                      rows=[(t("Voice at night"), duration(c["night_voice"])),
                            (t("Gaming at night"), duration(c["night_gaming"])),
                            (t("Messages at night"), number(c["night_messages"]))]))
    awards = classify(stats, settings["awards"], settings["language"],
                      text_available=settings["categories"]["text"])
    if awards:
        pages.append(page("Personality and awards", hero=awards[0][0],
                          subtitle=awards[0][1], rows=awards[1:]))
    else:
        pages.append(page("Personality and awards", hero=t("Still finding your rhythm"),
                          subtitle=t("More activity is needed for an award.")))
    joke = t("Apparently, bedtime is negotiable.") if settings["humor"] and c["night_voice"] >= 7200 else ""
    pages.append(page("Wrapped at a glance", hero=name, subtitle=joke, emoji="✨", motif="cover", rows=[
        (t("Connected"), duration(c["voice"])),
        (t("Gaming time"), duration(c["gaming"])),
        (t("Messages"), number(c["messages"])),
        (t("Voice companions"), number(c["companions"])),
        (t("Personality and awards"), awards[0][0] if awards else t("Still finding your rhythm")),
    ]))
    return pages


def rank(members, metric):
    return sorted(((key, s.counts[metric]) for key, s in members.items() if s.counts[metric]),
                  key=lambda item: (-item[1], item[0]))


def server_awards(members, pairs, names, language, disabled=()):
    rows = []
    for metric, labels in SERVER_AWARDS.items():
        leaders = rank(members, metric)
        if leaders and metric not in disabled:
            key, value = leaders[0]
            text = duration(value) if metric in TIME_AWARDS else number(value)
            rows.append((labels[language == "nl"], f"{names[key]} · {text}"))
    if pairs and "duo" not in disabled:
        (a, b), value = min(pairs.items(), key=lambda entry: (-entry[1], entry[0]))
        rows.append((translator(language)("Most dedicated duo"),
                     f"{names[a]} + {names[b]} · {duration(value)}"))
    return rows


def server(name, stats, members, pairs, names, channel_names, period, settings, started, previous):
    t = translator(settings["language"])
    heading = coverage(period, started, t)

    def page(title, **kwargs):
        return Page(heading, t(title), **kwargs)

    if not stats.members:
        pages = [page("Server activity", hero=name, subtitle=t("No activity was observed for this period."))]
        if stats.observation:
            pages.append(observation_page(stats, period, page, t))
        return pages
    totals = [("Voice hours (member-hours)", duration(stats.counts["voice"])),
              ("Gaming time (member-hours)", duration(stats.counts["gaming"])),
              ("Messages", number(stats.counts["messages"])),
              ("Active members", number(len(stats.members))),
              ("Unique games", number(len(stats.games)))]
    pages = [page("Server activity", hero=name, rows=[(t(label), value) for label, value in totals])]
    pages.append(observation_page(stats, period, page, t))
    if stats.new_members or stats.returning_members:
        pages.append(page("Participation", subtitle=t("Based on retained activity in this report's scope."), rows=[
            (t("First observed this period"), number(stats.new_members)),
            (t("Previously observed"), number(stats.returning_members)),
        ]))
    if stats.channel_elapsed:
        elapsed = [(channel_names[key], value, duration(value))
                   for key, value in stats.channel_elapsed.most_common() if key in channel_names][:5]
        peaks = [(channel_names[key], value, number(value))
                 for key, value in stats.channel_peak.most_common() if key in channel_names][:5]
        pages.append(page("Occupied voice time", subtitle=t("Sum of elapsed time across measured channels."),
                          hero=duration(sum(stats.channel_elapsed.values())), bars=elapsed))
        if peaks:
            pages.append(page("Peak voice occupancy", subtitle=t("Simultaneous tracked members per channel."),
                              bars=peaks))
    if stats.games:
        pages.append(games_page(stats, page, settings))
    pages.extend(game_moment_pages(stats, page, t, period, settings))
    kind = activity_kind(stats)
    if kind:
        format_value = number if kind == "messages" else duration
        months = [(month, value, format_value(value)) for (metric, month), value
                  in sorted(stats.months.items()) if metric == kind][-12:]
        pages.append(page("Monthly trends", subtitle=t(
            {"voice": "Voice", "gaming": "Gaming time", "messages": "Messages"}[kind]), bars=months))
    pages.extend(trend_pages(stats, page, t))
    for metric in ("voice", "messages"):
        bars = [(channel_names[key], value, (duration if metric == "voice" else number)(value))
                for key, value in stats.channels[metric].most_common() if key in channel_names][:5]
        if bars:
            pages.append(page("Top channels", subtitle=t("Voice" if metric == "voice" else "Messages"),
                              bars=bars))
    for metric, label in (("voice", "Voice"), ("messages", "Messages"), ("gaming", "Gaming time")):
        leaders = rank(members, metric)[:5]
        if leaders:
            pages.append(page("Top members", subtitle=t(label), bars=[
                (names[key], value, number(value) if metric == "messages" else duration(value))
                for key, value in leaders]))
    awards = server_awards(members, pairs, names, settings["language"],
                           {key.removeprefix("server-") for key, options in settings["awards"].items()
                            if key.startswith("server-") and options.get("disabled")})
    if awards:
        pages.append(page("Server awards", rows=awards))
    if pairs:
        pages.append(page("Most dedicated duo", bars=[
            (f"{names[a]} + {names[b]}", value, duration(value))
            for (a, b), value in sorted(pairs.items(), key=lambda entry: (-entry[1], entry[0]))[:5]
        ]))
    if previous and previous.members:
        pages.append(page("Current vs. previous", rows=[
            (t(label), f"{fmt(stats.counts[key])} / {fmt(previous.counts[key])}")
            for key, label, fmt in (("voice", "Voice", duration), ("gaming", "Gaming time", duration),
                                    ("messages", "Messages", number))]))
    return pages


def comparison(people, summaries, period, settings, started):
    t = translator(settings["language"])
    left, right = summaries
    rows = []
    for metric, label, fmt in (("voice", "Voice", duration), ("gaming", "Gaming time", duration),
                               ("messages", "Messages", number), ("games", "Unique games", number)):
        rows.append((t(label), " / ".join(fmt(item.counts[metric]) for item in summaries)))
    rows.append((t("Shared voice time"), duration(left.companions[people[1].id])))
    common = sorted(left.games.keys() & right.games.keys(), key=str.casefold)
    if common:
        rows.append((t("Common observed games"), ", ".join(game_title(settings, game) for game in common[:10])))
    hours = []
    awards_by_member = []
    for summary in summaries:
        hour = favorite(summary.hours, activity_kind(summary))
        hours.append("—" if hour is None else f"{hour:02}:00")
        awards = classify(summary, settings["awards"], settings["language"],
                          text_available=settings["categories"]["text"])
        awards_by_member.append(", ".join(title for title, _ in awards)
                                or t("Still finding your rhythm"))
    rows.append((t("Favorite hour"), " / ".join(hours)))
    rows.append((t("Personality and awards"), " / ".join(awards_by_member)))
    return [Page(coverage(period, started, t), t("Member comparison"),
                 subtitle=" / ".join(p.display_name for p in people), rows=rows)]
