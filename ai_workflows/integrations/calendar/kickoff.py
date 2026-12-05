"""Kickoff meeting: default slot and .ics export (design §4.1 calendar integration)."""

from datetime import UTC, datetime, timedelta

from ics import Calendar, Event

from models.config.settings import get_settings

DEFAULT_DELAY_DAYS = 2
DEFAULT_HOUR_UTC = 10
DURATION = timedelta(minutes=45)


def default_kickoff_time(accepted_at: datetime) -> datetime:
    """Two days after acceptance, 10:00 UTC (user decision)."""
    d = (accepted_at.astimezone(UTC) + timedelta(days=DEFAULT_DELAY_DAYS)).date()
    return datetime(d.year, d.month, d.day, DEFAULT_HOUR_UTC, 0, tzinfo=UTC)


def parse_proposed_time(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)


def write_ics(proposal_ref: str, start: datetime, attendees: list[str], description: str) -> str:
    cal = Calendar()
    ev = Event(
        name=f"Kickoff: proposal {proposal_ref}",
        begin=start,
        duration=DURATION,
        description=description,
        uid=f"{proposal_ref.lower()}-kickoff@rfp-response",
    )
    for a in attendees:
        ev.add_attendee(a)
    cal.events.add(ev)
    folder = get_settings().storage_dir / "kickoff"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{proposal_ref}.ics"
    path.write_text(cal.serialize())
    return str(path)
