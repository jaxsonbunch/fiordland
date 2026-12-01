from datetime import timedelta

from fiordland_bot import text


def test_parse_duration():
    assert text.parse_duration("1h30m") == timedelta(hours=1, minutes=30)
    assert text.parse_duration("2d") == timedelta(days=2)
    assert text.parse_duration("1w 2d 3h 4m 5s") == timedelta(weeks=1, days=2, hours=3, minutes=4, seconds=5)
    for bad in ("", "abc", "10", "0m", "1h foo", "foo 1h"):
        assert text.parse_duration(bad) is None, bad


def test_format_duration():
    assert text.format_duration(timedelta(days=2, hours=4, minutes=3)) == "2d 4h"
    assert text.format_duration(90) == "1m 30s"
    assert text.format_duration(0) == "0s"
    assert text.format_duration(3600 * 24 * 8) == "1w 1d"


def test_clip():
    assert text.clip("hello", 10) == "hello"
    assert text.clip("hello world", 8) == "hello..."
    assert len(text.clip("x" * 100, 20)) <= 20
    assert text.clip(None, 5) == ""


def test_fill_leaves_unknown_placeholders():
    assert text.fill("Hi {user} from {server} {nope}", {"user": "a", "server": "b"}) == "Hi a from b {nope}"


def test_safety_helpers():
    assert "@\u200beveryone" in text.mention_safe("@everyone")
    assert text.code("a`b") == "`a'b`"
    assert "```" not in text.block("x ``` y").split("\n", 1)[1].rsplit("\n", 1)[0]
    assert text.human_bytes(2_818_965_504) == "2.8 GB"
    assert text.plural(1, "case") == "1 case" and text.plural(2, "case") == "2 cases"
