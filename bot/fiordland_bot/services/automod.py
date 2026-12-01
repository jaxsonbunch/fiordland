"""Message rules. The engine works on plain data so it can be tested without Discord."""

from __future__ import annotations

import re
from collections import defaultdict, deque
from dataclasses import dataclass, field
from urllib.parse import urlparse

INVITE = re.compile(r"(?:discord(?:app)?\.com/invite|discord\.gg|discord\.me)/[\w-]+", re.IGNORECASE)
URL = re.compile(r"https?://[^\s<>()]+", re.IGNORECASE)
DUPLICATE_WINDOW = 30.0
DUPLICATE_LIMIT = 3


@dataclass(frozen=True)
class Rules:
    spam: bool = True
    spam_count: int = 6
    spam_window: int = 8
    duplicates: bool = True
    invites: bool = True
    links: bool = False
    allowed_domains: tuple[str, ...] = ()
    mentions: bool = True
    mention_limit: int = 6
    caps: bool = False
    caps_percent: int = 70
    words: tuple[str, ...] = ()

    @classmethod
    def from_settings(cls, settings) -> Rules:
        def lines(key: str) -> tuple[str, ...]:
            return tuple(line.strip().lower() for line in settings[key].splitlines() if line.strip())

        return cls(
            spam=settings["automod.spam"], spam_count=settings["automod.spam_count"], spam_window=settings["automod.spam_window"],
            duplicates=settings["automod.duplicates"], invites=settings["automod.invites"], links=settings["automod.links"],
            allowed_domains=lines("automod.allowed_domains"), mentions=settings["automod.mentions"], mention_limit=settings["automod.mention_limit"],
            caps=settings["automod.caps"], caps_percent=settings["automod.caps_percent"], words=lines("automod.words"),
        )


@dataclass(frozen=True)
class Violation:
    rule: str
    detail: str = ""


@dataclass
class _Track:
    times: deque = field(default_factory=lambda: deque(maxlen=60))
    texts: deque = field(default_factory=lambda: deque(maxlen=12))


def host_allowed(host: str, allowed: tuple[str, ...]) -> bool:
    host = host.lower().rstrip(".")
    return any(host == domain or host.endswith("." + domain) for domain in allowed)


def normalise(text: str) -> str:
    return re.sub(r"\s+", " ", text.strip().lower())


class AutomodEngine:
    def __init__(self) -> None:
        self._tracks: dict[tuple[int, int], _Track] = defaultdict(_Track)

    def forget(self, guild_id: int, user_id: int) -> None:
        self._tracks.pop((guild_id, user_id), None)

    def evaluate(self, guild_id: int, user_id: int, content: str, mention_count: int, now: float, rules: Rules) -> Violation | None:
        track = self._tracks[(guild_id, user_id)]
        track.times.append(now)
        norm = normalise(content)
        track.texts.append((now, norm))

        if rules.invites and INVITE.search(content):
            return Violation("Invite link")
        if rules.links:
            for match in URL.finditer(content):
                host = urlparse(match.group(0)).hostname or ""
                if not host_allowed(host, rules.allowed_domains):
                    return Violation("Link", host)
        if rules.mentions and mention_count > rules.mention_limit:
            return Violation("Mass mentions", f"{mention_count} mentions")
        if rules.words:
            for word in rules.words:
                if re.search(rf"(?<!\w){re.escape(word)}(?!\w)", content, re.IGNORECASE):
                    return Violation("Blocked word")
        if rules.caps:
            letters = [c for c in content if c.isalpha()]
            if len(letters) >= 12 and sum(1 for c in letters if c.isupper()) * 100 / len(letters) >= rules.caps_percent:
                return Violation("Capital letters")
        if rules.spam:
            recent = [t for t in track.times if now - t <= rules.spam_window]
            if len(recent) > rules.spam_count:
                return Violation("Message spam", f"{len(recent)} messages in {rules.spam_window}s")
        if rules.duplicates and len(norm) > 5:
            same = [t for t, text in track.texts if text == norm and now - t <= DUPLICATE_WINDOW]
            if len(same) >= DUPLICATE_LIMIT:
                return Violation("Repeated message")
        return None


class RaidDetector:
    """Counts joins in a sliding window and fires once per cooldown."""

    def __init__(self, cooldown: float = 300.0) -> None:
        self._joins: dict[int, deque] = defaultdict(deque)
        self._last: dict[int, float] = {}
        self.cooldown = cooldown

    def record(self, guild_id: int, name: str, now: float, joins: int, window: int) -> list[str] | None:
        queue = self._joins[guild_id]
        queue.append((now, name))
        while queue and now - queue[0][0] > window:
            queue.popleft()
        if len(queue) >= joins and now - self._last.get(guild_id, -1e12) >= self.cooldown:
            self._last[guild_id] = now
            return [n for _, n in queue]
        return None
