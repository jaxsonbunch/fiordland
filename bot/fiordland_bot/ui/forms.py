"""Modal forms built from small field descriptions.

    await ask(interaction, "Edit reason", [Text("reason", "Reason", value=old, style="long")], handler)

The handler receives the submit interaction and a dict of field id to value.
"""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, field

import discord
from discord import ui

from ..respond import fail

log = logging.getLogger(__name__)

Handler = Callable[[discord.Interaction, dict[str, str]], Awaitable[None]]


@dataclass
class Text:
    id: str
    label: str
    value: str = ""
    placeholder: str = ""
    style: str = "short"  # short or long
    required: bool = True
    min_length: int = 0
    max_length: int = 300
    hint: str | None = None


@dataclass
class Choice:
    id: str
    label: str
    options: Sequence[tuple[str, str]]  # (value, label)
    default: str | None = None
    hint: str | None = None
    required: bool = True


@dataclass
class Form:
    title: str
    fields: Sequence[Text | Choice]
    handler: Handler
    inputs: dict[str, ui.Item] = field(default_factory=dict)

    def build(self) -> ui.Modal:
        modal = ui.Modal(title=self.title[:45], timeout=900)
        for spec in self.fields[:5]:
            if isinstance(spec, Text):
                widget: ui.Item = ui.TextInput(
                    style=discord.TextStyle.paragraph if spec.style == "long" else discord.TextStyle.short,
                    placeholder=spec.placeholder[:100] or None,
                    default=spec.value[: spec.max_length] or None,
                    required=spec.required,
                    min_length=spec.min_length or None,
                    max_length=spec.max_length,
                )
            else:
                widget = ui.Select(
                    options=[discord.SelectOption(label=lbl[:100], value=val, default=(val == spec.default)) for val, lbl in spec.options[:25]],
                    required=spec.required,
                )
            self.inputs[spec.id] = widget
            modal.add_item(ui.Label(text=spec.label[:45], component=widget, description=(spec.hint or None) and spec.hint[:100]))

        async def on_submit(interaction: discord.Interaction) -> None:
            values: dict[str, str] = {}
            for key, widget in self.inputs.items():
                if isinstance(widget, ui.TextInput):
                    values[key] = widget.value
                else:
                    values[key] = widget.values[0] if widget.values else ""
            await self.handler(interaction, values)

        async def on_error(interaction: discord.Interaction, error: Exception) -> None:
            log.exception("form failed", exc_info=error)
            try:
                await fail(interaction, "Something went wrong with that form.")
            except discord.HTTPException:
                pass

        modal.on_submit = on_submit
        modal.on_error = on_error
        return modal


async def ask(interaction: discord.Interaction, title: str, fields: Sequence[Text | Choice], handler: Handler) -> None:
    await interaction.response.send_modal(Form(title, fields, handler).build())
