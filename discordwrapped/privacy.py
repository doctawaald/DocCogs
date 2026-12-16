def allowed(member, settings, preference):
    if member.bot or any(role.id in settings["ignored_roles"] for role in member.roles):
        return False
    consent = preference[0] if preference else None
    return consent == 1 if settings["consent"] == "optin" else consent != 0


def visibility(settings, preference):
    return (preference[1] if preference else None) or settings["visibility"]


def can_rank(settings, preference):
    return bool(preference and preference[0] != 0 and preference[2]
                and visibility(settings, preference) == "public")


def ignored(channel, settings):
    if channel is None:
        return True
    identifiers = {channel.id, getattr(channel, "parent_id", None), getattr(channel, "category_id", None)}
    parent = getattr(channel, "parent", None)
    if parent:
        identifiers.add(getattr(parent, "category_id", None))
    return any(identifier in settings["ignored_channels"] for identifier in identifiers)
