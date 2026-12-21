"""Pick one organization from the token's authorized set.

A login token can carry every organization the caller belongs to. Credential
resolution needs one current organization, and that id has to be one of the
ids the token actually grants.
"""


def choose_active_team(active_ids, organization_id=None):
    active = []
    for item in active_ids or []:
        try:
            value = int(item)
        except (TypeError, ValueError):
            continue
        if value > 0 and value not in active:
            active.append(value)
    if organization_id not in (None, ""):
        try:
            chosen = int(organization_id)
        except (TypeError, ValueError):
            return None
        return chosen if chosen in active else None
    if len(active) == 1:
        return active[0]
    return None
