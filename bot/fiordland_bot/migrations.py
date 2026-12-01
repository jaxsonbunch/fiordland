"""Schema history. Append only: once a migration has shipped it is never edited."""

MIGRATIONS: list[str] = [
    # 1: core
    """
    CREATE TABLE kv (
        key   TEXT PRIMARY KEY,
        value TEXT NOT NULL
    );
    CREATE TABLE settings (
        guild_id INTEGER NOT NULL,
        key      TEXT    NOT NULL,
        value    TEXT    NOT NULL,
        PRIMARY KEY (guild_id, key)
    );
    """,
    # 2: moderation cases
    """
    CREATE TABLE cases (
        id              INTEGER PRIMARY KEY AUTOINCREMENT,
        guild_id        INTEGER NOT NULL,
        number          INTEGER NOT NULL,
        user_id         INTEGER NOT NULL,
        moderator_id    INTEGER NOT NULL,
        action          TEXT    NOT NULL,
        reason          TEXT,
        created_at      INTEGER NOT NULL,
        expires_at      INTEGER,
        active          INTEGER NOT NULL DEFAULT 1,
        source          TEXT    NOT NULL DEFAULT 'bot',
        log_channel_id  INTEGER,
        log_message_id  INTEGER,
        UNIQUE (guild_id, number)
    );
    CREATE INDEX cases_user ON cases (guild_id, user_id);
    CREATE INDEX cases_due ON cases (expires_at) WHERE active = 1 AND expires_at IS NOT NULL;
    """,
    # 3: tickets
    """
    CREATE TABLE tickets (
        id            INTEGER PRIMARY KEY AUTOINCREMENT,
        guild_id      INTEGER NOT NULL,
        number        INTEGER NOT NULL,
        channel_id    INTEGER NOT NULL UNIQUE,
        opener_id     INTEGER NOT NULL,
        category      TEXT    NOT NULL,
        answers       TEXT    NOT NULL DEFAULT '{}',
        status        TEXT    NOT NULL DEFAULT 'open',
        claimed_by    INTEGER,
        priority      TEXT    NOT NULL DEFAULT 'normal',
        private       INTEGER NOT NULL DEFAULT 0,
        created_at    INTEGER NOT NULL,
        last_activity INTEGER NOT NULL,
        closed_at     INTEGER,
        closed_by     INTEGER,
        close_reason  TEXT,
        rating        INTEGER,
        UNIQUE (guild_id, number)
    );
    CREATE INDEX tickets_opener ON tickets (guild_id, opener_id, status);
    CREATE INDEX tickets_open ON tickets (status, last_activity);
    """,
    # 4: community tools
    """
    CREATE TABLE tags (
        guild_id   INTEGER NOT NULL,
        name       TEXT    NOT NULL,
        content    TEXT    NOT NULL,
        author_id  INTEGER NOT NULL,
        uses       INTEGER NOT NULL DEFAULT 0,
        created_at INTEGER NOT NULL,
        PRIMARY KEY (guild_id, name)
    );
    CREATE TABLE suggestions (
        id          INTEGER PRIMARY KEY AUTOINCREMENT,
        guild_id    INTEGER NOT NULL,
        number      INTEGER NOT NULL,
        author_id   INTEGER NOT NULL,
        channel_id  INTEGER,
        message_id  INTEGER,
        content     TEXT    NOT NULL,
        status      TEXT    NOT NULL DEFAULT 'open',
        decided_by  INTEGER,
        reason      TEXT,
        created_at  INTEGER NOT NULL,
        UNIQUE (guild_id, number)
    );
    CREATE TABLE suggestion_votes (
        suggestion_id INTEGER NOT NULL,
        user_id       INTEGER NOT NULL,
        vote          INTEGER NOT NULL,
        PRIMARY KEY (suggestion_id, user_id)
    );
    CREATE TABLE starboard (
        guild_id        INTEGER NOT NULL,
        message_id      INTEGER NOT NULL,
        channel_id      INTEGER NOT NULL,
        author_id       INTEGER NOT NULL,
        star_message_id INTEGER,
        stars           INTEGER NOT NULL DEFAULT 0,
        PRIMARY KEY (guild_id, message_id)
    );
    CREATE TABLE polls (
        id         INTEGER PRIMARY KEY AUTOINCREMENT,
        guild_id   INTEGER NOT NULL,
        channel_id INTEGER NOT NULL,
        message_id INTEGER,
        author_id  INTEGER NOT NULL,
        question   TEXT    NOT NULL,
        options    TEXT    NOT NULL,
        multi      INTEGER NOT NULL DEFAULT 0,
        ends_at    INTEGER,
        closed     INTEGER NOT NULL DEFAULT 0
    );
    CREATE TABLE poll_votes (
        poll_id INTEGER NOT NULL,
        user_id INTEGER NOT NULL,
        option  INTEGER NOT NULL,
        PRIMARY KEY (poll_id, user_id, option)
    );
    CREATE TABLE role_menus (
        id         INTEGER PRIMARY KEY AUTOINCREMENT,
        guild_id   INTEGER NOT NULL,
        channel_id INTEGER NOT NULL,
        message_id INTEGER,
        title      TEXT    NOT NULL,
        description TEXT,
        entries    TEXT    NOT NULL,
        exclusive  INTEGER NOT NULL DEFAULT 0
    );
    CREATE TABLE saved_messages (
        guild_id   INTEGER NOT NULL,
        name       TEXT    NOT NULL,
        data       TEXT    NOT NULL,
        author_id  INTEGER NOT NULL,
        updated_at INTEGER NOT NULL,
        PRIMARY KEY (guild_id, name)
    );
    """,
    # 5: economy
    """
    CREATE TABLE wallets (
        guild_id   INTEGER NOT NULL,
        user_id    INTEGER NOT NULL,
        balance    INTEGER NOT NULL DEFAULT 0,
        streak     INTEGER NOT NULL DEFAULT 0,
        last_daily INTEGER NOT NULL DEFAULT 0,
        last_work  INTEGER NOT NULL DEFAULT 0,
        won        INTEGER NOT NULL DEFAULT 0,
        lost       INTEGER NOT NULL DEFAULT 0,
        games      INTEGER NOT NULL DEFAULT 0,
        PRIMARY KEY (guild_id, user_id)
    );
    CREATE INDEX wallets_rank ON wallets (guild_id, balance);
    CREATE TABLE inventory (
        guild_id INTEGER NOT NULL,
        user_id  INTEGER NOT NULL,
        item     TEXT    NOT NULL,
        count    INTEGER NOT NULL DEFAULT 1,
        PRIMARY KEY (guild_id, user_id, item)
    );
    """,
    # 6: sticky messages
    """
    CREATE TABLE stickies (
        channel_id INTEGER PRIMARY KEY,
        guild_id   INTEGER NOT NULL,
        kind       TEXT    NOT NULL,
        body       TEXT    NOT NULL,
        message_id INTEGER,
        paused     INTEGER NOT NULL DEFAULT 0,
        author_id  INTEGER NOT NULL,
        created_at INTEGER NOT NULL
    );
    CREATE INDEX stickies_guild ON stickies (guild_id);
    """,
]
