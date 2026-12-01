from fiordland_bot.services.automod import AutomodEngine, RaidDetector, Rules, host_allowed

RULES = Rules(allowed_domains=("fiordlandlinux.org", "github.com"), links=True, caps=True, words=("badword",))


def run(content, mentions=0, now=0.0, rules=RULES, user=1, engine=None):
    return (engine or AutomodEngine()).evaluate(1, user, content, mentions, now, rules)


def test_invites_links_and_domains():
    assert run("join discord.gg/abc123").rule == "Invite link"
    assert run("come to https://discord.com/invite/xyz").rule == "Invite link"
    assert run("see https://evil.example/x").rule == "Link"
    assert run("see https://docs.github.com/en") is None
    assert run("see https://notgithub.com") is not None
    assert host_allowed("a.b.fiordlandlinux.org", ("fiordlandlinux.org",))
    assert not host_allowed("fiordlandlinux.org.evil.com", ("fiordlandlinux.org",))


def test_mentions_caps_and_words():
    assert run("hi", mentions=7).rule == "Mass mentions"
    assert run("hi", mentions=6) is None
    assert run("THIS IS ALL CAPITAL LETTERS").rule == "Capital letters"
    assert run("Short YES") is None
    assert run("this is a BadWord here").rule == "Blocked word"
    assert run("a badwords list") is None


def test_spam_window_and_duplicates():
    engine = AutomodEngine()
    hit = None
    for i in range(7):
        hit = run(f"message {i}", now=i * 0.5, engine=engine)
    assert hit.rule == "Message spam"
    engine = AutomodEngine()
    results = [run("same text here", now=i * 2.0, engine=engine, rules=Rules(spam=False)) for i in range(3)]
    assert results[:2] == [None, None] and results[2].rule == "Repeated message"
    slow = AutomodEngine()
    assert all(run("same text here", now=i * 40.0, engine=slow, rules=Rules(spam=False)) is None for i in range(5))


def test_users_are_tracked_separately():
    engine = AutomodEngine()
    for i in range(6):
        run(f"m{i}", now=i * 0.1, engine=engine, user=1)
    assert run("m", now=0.7, engine=engine, user=2) is None


def test_raid_detector_fires_once_per_cooldown():
    raids = RaidDetector(cooldown=100)
    fired = [raids.record(1, f"u{i}", float(i), 5, 30) for i in range(8)]
    assert fired[:4] == [None] * 4 and fired[4] is not None and fired[5:] == [None] * 3
    assert raids.record(1, "late", 500.0, 5, 30) is None
