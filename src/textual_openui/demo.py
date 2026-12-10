"""Run an offline OpenUI example, a local file, or piped raw OpenUI Lang."""

from __future__ import annotations

import argparse
import asyncio
import sys
from importlib.resources import files
from pathlib import Path

from rich.text import Text
from textual.app import App, ComposeResult
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.widgets import Footer, Static

from .renderer import OpenUI


class Demo(App):
    TITLE = "Textual OpenUI"
    BINDINGS = [("ctrl+r", "replay", "Replay stream"), ("ctrl+q", "quit", "Quit")]
    CSS = """
    Screen { background: #0a1722; color: #d7e6ed; }
    #banner { height: 3; padding: 1 2; background: #173244; color: #a9ebeb; text-style: bold; }
    #panels { height: 1fr; padding: 1 2 0 2; }
    #view { width: 67%; height: 1fr; padding: 0 2 0 0; }
    #sidebar { width: 33%; height: 1fr; background: #0e202e; padding: 1; border: round #355369; }
    #source-label { height: 2; text-style: bold; color: #67dacc; }
    #source { height: 1fr; color: #a4bfcc; }
    #status { height: 2; color: #67dacc; text-style: bold; }
    #events { height: 5; padding: 0 1; background: #173244; color: #ffcb85; }
    Footer { background: #173244; color: #a9ebeb; }
    """

    def __init__(self, source: str, *, delay: float = 0.075, chunk_size: int = 14):
        super().__init__()
        self.source = source
        self.delay = delay
        self.chunk_size = chunk_size

    def compose(self) -> ComposeResult:
        yield Static("◈  TEXTUAL OPENUI    /    NATIVE STREAM RENDERER", id="banner")
        with Horizontal(id="panels"):
            with VerticalScroll(id="view"):
                yield OpenUI()
            with Vertical(id="sidebar"):
                yield Static("01   /   OPENUI LANG SOURCE", id="source-label")
                yield Static("", id="status")
                yield Static("", id="source")
                yield Static("02   /   HOST EVENTS\n\nWaiting for an interaction.", id="events")
        yield Footer()

    def on_mount(self):
        self.action_replay()

    def action_replay(self):
        self.run_worker(self._stream(), group="openui-stream", exclusive=True)

    async def _stream(self):
        renderer = self.query_one(OpenUI)
        await renderer.reset()
        self.query_one("#events", Static).update("02   /   HOST EVENTS\n\nWaiting for an interaction.")
        display = self.query_one("#source", Static)
        status = self.query_one("#status", Static)
        for pos in range(0, len(self.source), self.chunk_size):
            chunk = self.source[pos:pos + self.chunk_size]
            await renderer.feed(chunk)
            end = pos + len(chunk)
            status.update(f"●  STREAMING   {end:,} / {len(self.source):,} chars")
            display.update(Text(self.source[:end][-900:]))
            await asyncio.sleep(self.delay)
        await renderer.finish()
        status.update(f"●  COMPLETE   {len(self.source):,} chars")
        if renderer.errors:
            self.query_one("#events", Static).update(Text("\n".join(renderer.errors)))

    def on_open_ui_action_requested(self, event: OpenUI.ActionRequested):
        state = event.form_state
        headline = event.params.get("message", event.params.get("url", ""))
        details = " · ".join(f"{key}: {value}" for key, value in state.items() if value not in (None, ""))
        self.query_one("#events", Static).update(
            Text(f"02   /   HOST EVENTS\n\n↳ {headline}\n{details or event.kind}")
        )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("file", nargs="?", type=Path, help="OpenUI Lang file (default: bundled demo)")
    parser.add_argument("--delay", type=float, default=0.075, help="seconds between chunks")
    parser.add_argument("--chunk-size", type=int, default=14, help="characters per chunk")
    args = parser.parse_args()
    if args.delay < 0 or args.chunk_size < 1:
        parser.error("delay must be nonnegative and chunk size must be positive")
    if args.file:
        source = args.file.read_text(encoding="utf-8")
    elif not sys.stdin.isatty():
        source = sys.stdin.read()
    else:
        source = files("textual_openui").joinpath("night_shift.openui").read_text(encoding="utf-8")
    Demo(source, delay=args.delay, chunk_size=args.chunk_size).run()


if __name__ == "__main__":
    main()
