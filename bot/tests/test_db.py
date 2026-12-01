import sqlite3

from fiordland_bot.db import MIGRATIONS, Database
from tests.helpers import sync


@sync
async def test_migrations_apply_and_are_idempotent(tmp_path):
    db = Database(tmp_path / "t.db")
    await db.open()
    assert await db.scalar("PRAGMA user_version") == len(MIGRATIONS)
    await db.migrate()
    assert await db.scalar("PRAGMA user_version") == len(MIGRATIONS)
    await db.close()


@sync
async def test_write_and_read(tmp_path):
    db = Database(tmp_path / "t.db")
    await db.open()
    await db.execute("INSERT INTO kv (key, value) VALUES (?, ?)", ("a", "1"))
    assert (await db.one("SELECT value FROM kv WHERE key = ?", ("a",)))["value"] == "1"
    assert await db.scalar("SELECT value FROM kv WHERE key = ?", ("missing",), default="x") == "x"
    await db.executemany("INSERT INTO kv (key, value) VALUES (?, ?)", [("b", "2"), ("c", "3")])
    assert len(await db.all("SELECT * FROM kv")) == 3
    await db.close()


@sync
async def test_atomic_rolls_back(tmp_path):
    db = Database(tmp_path / "t.db")
    await db.open()

    def work(conn):
        conn.execute("INSERT INTO kv (key, value) VALUES ('x', '1')")
        raise RuntimeError("stop")

    try:
        await db.atomic(work)
    except RuntimeError:
        pass
    assert await db.scalar("SELECT COUNT(*) FROM kv") == 0
    await db.close()


@sync
async def test_in_memory_database():
    db = Database(":memory:")
    await db.open()
    await db.execute("INSERT INTO kv (key, value) VALUES ('a', 'b')")
    assert await db.scalar("SELECT COUNT(*) FROM kv") == 1
    await db.close()


def test_failed_migration_does_not_advance(tmp_path):
    from fiordland_bot import db as dbmod

    dbmod.MIGRATIONS.append("CREATE TABLE broken (id INTEGER); THIS IS NOT SQL")
    try:
        database = Database(tmp_path / "bad.db")
        try:
            import asyncio

            asyncio.run(database.open())
        except sqlite3.OperationalError:
            pass
        else:
            raise AssertionError("expected the migration to fail")
        conn = sqlite3.connect(tmp_path / "bad.db")
        assert conn.execute("PRAGMA user_version").fetchone()[0] == len(dbmod.MIGRATIONS) - 1
        conn.close()
    finally:
        dbmod.MIGRATIONS.pop()
