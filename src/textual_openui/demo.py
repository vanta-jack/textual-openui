"""Run an offline OpenUI example, a local file, or piped raw OpenUI Lang."""

from __future__ import annotations

import argparse
import asyncio
import os
import sys
from collections.abc import AsyncIterator, Callable
from importlib.resources import files
from pathlib import Path
from urllib.error import HTTPError, URLError

from rich.text import Text
from textual.app import App, ComposeResult
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.widgets import Footer, Static

from .live import completions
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

    def __init__(self, source: str = "", *, delay: float = 0.075, chunk_size: int = 14,
                 live: Callable[[], AsyncIterator[str]] | None = None):
        super().__init__()
        self.source = source
        self.delay = delay
        self.chunk_size = chunk_size
        self.live = live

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
        self._start_stream()

    def action_replay(self):
        if self.live is None:
            self._start_stream()

    def check_action(self, action: str, parameters: tuple[object, ...]) -> bool | None:
        if action == "replay" and self.live is not None:
            return False
        return super().check_action(action, parameters)

    def _start_stream(self):
        self.run_worker(self._stream(), group="openui-stream", exclusive=True)

    async def _chunks(self):
        if self.live is not None:
            async for chunk in self.live():
                yield chunk
        else:
            for pos in range(0, len(self.source), self.chunk_size):
                yield self.source[pos:pos + self.chunk_size]
                await asyncio.sleep(self.delay)

    async def _stream(self):
        renderer = self.query_one(OpenUI)
        await renderer.reset()
        self.query_one("#events", Static).update("02   /   HOST EVENTS\n\nWaiting for an interaction.")
        display = self.query_one("#source", Static)
        status = self.query_one("#status", Static)
        total, recent = 0, ""
        status.update("●  WAITING FOR SOURCE")
        failure = None
        try:
            async for chunk in self._chunks():
                await renderer.feed(chunk)
                total += len(chunk)
                recent = (recent + chunk)[-900:]
                target = f" / {len(self.source):,}" if self.live is None else ""
                status.update(f"●  STREAMING   {total:,}{target} chars")
                display.update(Text(recent))
        except HTTPError as error:
            failure = f"Gateway refused the request (HTTP {error.code})."
        except (URLError, TimeoutError, ValueError, KeyError, TypeError):
            failure = "Could not read the Gateway stream."
        await renderer.finish()
        if failure:
            status.update(f"●  INTERRUPTED   {total:,} chars")
            self.query_one("#events", Static).update(Text(failure))
        else:
            status.update(f"●  COMPLETE   {total:,} chars")
        if not failure and renderer.errors:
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
    parser.add_argument("--live", metavar="PROMPT", help="stream a response from OpenUI Gateway")
    parser.add_argument("--model", help="OpenUI Gateway model used with --live")
    args = parser.parse_args()
    if args.delay < 0 or args.chunk_size < 1:
        parser.error("delay must be nonnegative and chunk size must be positive")
    if args.live is not None:
        api_key = os.environ.get("THESYS_API_KEY")
        if args.file or not args.model or not api_key:
            parser.error("--live requires --model and THESYS_API_KEY and cannot be used with a file")
        Demo(live=lambda: completions(args.live, model=args.model, api_key=api_key)).run()
        return
    if args.model:
        parser.error("--model requires --live")
    if args.file:
        source = args.file.read_text(encoding="utf-8")
    elif not sys.stdin.isatty():
        source = sys.stdin.read()
    else:
        source = files("textual_openui").joinpath("night_shift.openui").read_text(encoding="utf-8")
    Demo(source, delay=args.delay, chunk_size=args.chunk_size).run()


if __name__ == "__main__":
    main()
