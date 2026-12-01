from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

from fiordland_bot.cogs.sticky import Sticky as StickyCog
from fiordland_bot.services.embeds import EmbedDoc
from fiordland_bot.services.stickies import MAX_PER_SERVER, StickyStore, render_text
from tests.fakes import make_bot
from tests.helpers import sync


def fake_channel(channel_id=10, message_ids=(555, 556, 557)):
    channel = MagicMock()
    channel.id = channel_id
    channel.mention = f"<#{channel_id}>"
    channel.guild = SimpleNamespace(id=1, name="Fiordland", member_count=1280, me=object())
    channel.permissions_for.return_value = SimpleNamespace(view_channel=True, send_messages=True, embed_links=True, attach_files=True)
    channel.send = AsyncMock(side_effect=[SimpleNamespace(id=i) for i in message_ids])
    channel.deletes = []
    partial = MagicMock()
    partial.delete = AsyncMock(side_effect=lambda: channel.deletes.append(1))
    channel.get_partial_message.return_value = partial
    return channel


@sync
async def test_store_round_trip(tmp_path):
    bot = await make_bot(tmp_path)
    store = StickyStore(bot.db)
    await store.put(1, 10, "text", "read the rules", 7)
    await store.set_message(10, 99)
    sticky = await store.get(10)
    assert (sticky.kind, sticky.body, sticky.message_id, sticky.paused) == ("text", "read the rules", 99, False)
    await store.put(1, 10, "text", "new text", 7)
    assert (await store.get(10)).message_id == 99
    await store.set_paused(10, True)
    assert (await store.get(10)).paused
    assert await store.count(1) == 1
    await store.remove(10)
    assert await store.get(10) is None
    await bot.close()


@sync
async def test_stick_posts_replaces_and_unsticks(tmp_path):
    bot = await make_bot(tmp_path)
    cog = StickyCog(bot)
    channel = fake_channel()
    bot.get_channel = lambda cid: channel
    assert await cog.stick(channel, "text", "Ask in support, not here.", 7) is None
    assert channel.send.await_args.args[0] == render_text("Ask in support, not here.")
    assert (await cog.store.get(10)).message_id == 555
    await cog.stick(channel, "text", "Changed.", 7)
    assert len(channel.deletes) == 1 and (await cog.store.get(10)).message_id == 556
    assert await cog.unstick(10) is True
    assert len(channel.deletes) == 2 and await cog.store.get(10) is None
    assert await cog.unstick(10) is False
    await bot.close()


@sync
async def test_stick_refuses_bad_input(tmp_path):
    bot = await make_bot(tmp_path)
    cog = StickyCog(bot)
    channel = fake_channel()
    bot.get_channel = lambda cid: channel
    channel.permissions_for.return_value = SimpleNamespace(view_channel=True, send_messages=False, embed_links=True, attach_files=True)
    assert "send messages" in await cog.stick(channel, "text", "hi", 7)
    channel.permissions_for.return_value = SimpleNamespace(view_channel=True, send_messages=True, embed_links=True, attach_files=True)
    assert await cog.stick(channel, "doc", "{not json", 7)
    assert await cog.stick(channel, "doc", EmbedDoc().to_json(), 7)  # empty document
    for n in range(MAX_PER_SERVER):
        await cog.store.put(1, 1000 + n, "text", "x", 7)
    assert "already has" in await cog.stick(channel, "text", "one too many", 7)
    await bot.close()


@sync
async def test_doc_sticky_and_busy_channel_marks_pending(tmp_path):
    bot = await make_bot(tmp_path)
    cog = StickyCog(bot)
    channel = fake_channel()
    bot.get_channel = lambda cid: channel
    doc = EmbedDoc(title="Rules", description="Be kind.")
    assert await cog.stick(channel, "doc", doc.to_json(with_assets=True), 7) is None
    assert channel.send.await_args.kwargs["embed"].title == "Rules"
    bot._connection.user = SimpleNamespace(id=777)
    await cog.on_message(SimpleNamespace(channel=SimpleNamespace(id=10), author=SimpleNamespace(id=42)))
    assert 10 in cog.pending
    cog.pending.clear()
    await cog.on_message(SimpleNamespace(channel=SimpleNamespace(id=10), author=SimpleNamespace(id=777)))
    assert 10 not in cog.pending
    await bot.close()
