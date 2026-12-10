"""Stream OpenAI-compatible Chat Completions text deltas."""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator
from urllib.request import Request, urlopen


SYSTEM_PROMPT = """Return only raw OpenUI Lang, with no Markdown fences or prose.
Write one assignment per line. Start with root = Stack([section1, section2]).
Use forward references so the layout appears before data. Use these signatures:
Stack(children, direction?), Card(children, variant?, direction?),
CardHeader(title, subtitle?), TextContent(text, size?),
Callout(variant, title, description), Table([Col(label, values)]),
BarChart(labels, [Series(label, values)]), LineChart(labels, [Series(label, values)]),
Form(name, buttons, fields), FormControl(label, input, hint?),
Input(name, placeholder?, type?, rules?, value?),
Select(name, [SelectItem(value, label)], placeholder?, rules?, value?),
Buttons(buttons, direction?), Button(label, action?, variant?).
A button may use @ToAssistant(message, context?). Use double-quoted strings and
null for skipped optional arguments. Do not invoke tools.
"""


async def completions(prompt: str, *, model: str, api_key: str) -> AsyncIterator[str]:
    payload = {
        "model": model,
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": prompt},
        ],
        "stream": True,
    }
    request = Request(
        "https://api.thesys.dev/v1/chat/completions",
        data=json.dumps(payload).encode(),
        headers={"Authorization": "Bearer " + api_key, "Content-Type": "application/json"},
    )
    response = await asyncio.to_thread(urlopen, request, timeout=30)
    try:
        while line := await asyncio.to_thread(response.readline):
            if not line.startswith(b"data:"):
                continue
            payload = line[5:].strip()
            if payload == b"[DONE]":
                return
            event = json.loads(payload)
            if "error" in event:
                raise ValueError("gateway returned an error event")
            choices = event.get("choices", [])
            if choices and isinstance(delta := choices[0]["delta"].get("content"), str):
                yield delta
    finally:
        await asyncio.to_thread(response.close)
