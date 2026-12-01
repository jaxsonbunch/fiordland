from datetime import datetime, timezone

from fiordland_bot import schema  # noqa: F401  registers the settings
from fiordland_bot.services import tickets as t
from fiordland_bot.settings import SCHEMA
from tests.helpers import sync


def test_parse_and_format_questions_round_trip():
    text = "Package | Name and version | short | required\nWhat happened | Exact error | long | optional\n\n"
    questions = t.parse_questions(text)
    assert [q["label"] for q in questions] == ["Package", "What happened"]
    assert questions[1]["style"] == "long" and questions[1]["required"] is False
    assert t.parse_questions(t.format_questions(questions)) == questions


def test_questions_are_capped_and_unique():
    many = "\n".join(f"Same | x | short | required" for _ in range(9))
    questions = t.parse_questions(many)
    assert len(questions) == t.MAX_QUESTIONS
    assert len({q["id"] for q in questions}) == len(questions)


def test_default_categories_are_valid():
    cats = t.valid_categories(SCHEMA["tickets.categories"].default)
    assert len(cats) == 5
    assert t.valid_categories("nonsense") == [] and t.valid_categories([{"id": "x"}]) == []


def test_private_tickets_never_reach_ordinary_staff():
    plan = t.plan_access(opener_id=5, staff_roles=[1, 2], security_roles=[9], category_roles=[], private=True)
    assert plan["roles"] == [9] and plan["member"] == [5] and plan["hide_everyone"]
    open_plan = t.plan_access(opener_id=5, staff_roles=[1, 2], security_roles=[9], category_roles=[3], private=False)
    assert open_plan["roles"] == [1, 2, 3]
    fallback = t.plan_access(opener_id=5, staff_roles=[1], security_roles=[], category_roles=[], private=True)
    assert fallback["roles"] == [1]


def test_channel_names():
    assert t.channel_name("{category}-{number}", category="Security report", number=7, user="x") == "security-report-0007"
    assert t.channel_name("{user}", category="a", number=1, user="Taz Bunch!") == "taz-bunch"
    assert t.channel_name("!!!", category="a", number=3, user="x") == "ticket-0003"


def test_transcript_escapes_html():
    when = datetime(2026, 11, 30, 12, 0, tzinfo=timezone.utc)
    page = t.render_transcript("Ticket 7", [("Opened by", "<b>x</b>")], [t.TranscriptMessage("a<script>", 1, None, False, when, "hello <img src=x onerror=1> **bold** https://fiordlandlinux.org")])
    assert "<script>" not in page and "onerror=1>" not in page.replace("&lt;img src=x onerror=1&gt;", "")
    assert "<b>bold</b>" in page and 'href="https://fiordlandlinux.org"' in page


@sync
async def test_store_lifecycle(tmp_path):
    from fiordland_bot.db import Database

    db = Database(tmp_path / "t.db")
    await db.open()
    store = t.TicketStore(db)
    first = await store.create(1, 100, 5, "bug", {"tool": "tawaki"}, False)
    second = await store.create(1, 101, 6, "security", {}, True)
    other = await store.create(2, 200, 5, "bug", {}, False)
    assert (first.number, second.number, other.number) == (1, 2, 1)
    assert [x.number for x in await store.open_for(1, 5)] == [1]
    await store.claim(first.id, 9)
    await store.set_priority(first.id, "high")
    got = await store.by_channel(100)
    assert got.claimed_by == 9 and got.priority == "high" and got.answers == {"tool": "tawaki"}
    await store.close(first.id, 9, "done")
    await store.set_rating(first.id, 5)
    await store.set_rating(first.id, 1)
    closed = await store.by_id(first.id)
    assert closed.status == "closed" and closed.rating == 5 and closed.close_reason == "done"
    assert await store.all_open_channels() == {101, 200}
    assert await store.idle(1) == []
    await db.close()
