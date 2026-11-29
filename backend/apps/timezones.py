from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo


def possible_instants(wall: datetime, zone: ZoneInfo) -> list[datetime]:
    candidates = set()
    for fold in (0, 1):
        instant = wall.replace(tzinfo=zone, fold=fold).astimezone(timezone.utc)
        if instant.astimezone(zone).replace(tzinfo=None) == wall:
            candidates.add(instant)
    return sorted(candidates)


def rest_boundary(wall: datetime, zone: ZoneInfo, *, end: bool) -> datetime:
    options = possible_instants(wall, zone)
    if options:
        return options[-1] if end else options[0]

    # A skipped wall-clock boundary starts or ends at the first real minute after the gap.
    for minutes in range(1, 24 * 60 + 1):
        options = possible_instants(wall + timedelta(minutes=minutes), zone)
        if options:
            return options[0]
    raise ValueError("No valid time within a day of the rest boundary.")
