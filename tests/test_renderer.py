from importlib.resources import files

import pytest
from textual.app import App, ComposeResult
from textual.widgets import Button, Collapsible, DataTable, Input, Select, Static, TabbedContent

from textual_openui.demo import Demo
from textual_openui.parser import parse
from textual_openui.renderer import OpenUI
from textual_openui.runtime import Runtime


class Harness(App):
    def __init__(self):
        super().__init__()
        self.events = []

    def compose(self) -> ComposeResult:
        yield OpenUI()

    def on_open_ui_action_requested(self, event):
        self.events.append(event)


def labels(app):
    return [widget.render().plain for widget in app.query(Static)
            if hasattr(widget.render(), "plain")]


def test_value_statements_query_defaults_iteration_and_cycles():
    program = parse('''root = Stack([title, loop, broken])
rows = Query("host-tool", {}, [{n: 4}, {n: 2}])
title = TextContent("Top: " + @Sort(rows, "n", "desc")[0].n)
loop = @Each(rows, "row", TextContent("" + row.n))
broken = broken
''')
    title, loop, broken = Runtime(program).entry().args[0]
    assert title.args == ("Top: 4",)
    assert [item.args for item in loop] == [("4",), ("2",)]
    assert broken.name == "broken"


@pytest.mark.asyncio
async def test_stream_reuses_text_and_table_when_data_arrives():
    app = Harness()
    async with app.run_test(size=(100, 35)) as pilot:
        ui = app.query_one(OpenUI)
        await ui.feed('root = Stack([heading, grid, missing])\nheading = TextContent("Hel')
        await pilot.pause()
        assert "Hel" in labels(app) and "… missing" in labels(app)
        heading = next(w for w in ui.query(Static) if w.render().plain == "Hel")
        await ui.feed('lo")\ngrid = Table([Col("Name", rows.name)])\n')
        await pilot.pause()
        grid = ui.query_one(DataTable)
        assert heading.render().plain == "Hello" and grid.row_count == 0
        await ui.feed('rows = [{name: "Ada"}, {name: "Bo"}]\n')
        await ui.finish()
        await pilot.pause()
        assert ui.query_one(DataTable) is grid
        assert grid.row_count == 2
        assert "… missing" not in labels(app)
        assert not ui.errors


@pytest.mark.asyncio
async def test_bound_form_edit_reacts_and_actions_run_in_order():
    app = Harness()
    async with app.run_test(size=(100, 35)) as pilot:
        ui = app.query_one(OpenUI)
        await ui.feed('''$note = "start"
root = Stack([TextContent("Note: " + $note), form])
form = Form("handoff", Buttons([Button("Done", Action([@Set($note, $note + "!"), @ToAssistant("Queue", $note), @Reset($note)]))]), [FormControl("Note", Input("note", null, null, null, $note))])
''')
        await ui.finish()
        field = ui.query_one(Input)
        field.focus()
        await pilot.press("end", "x")
        await pilot.pause()
        assert ui.query_one(Input) is field
        assert field.value == "startx"
        assert "Note: startx" in labels(app)
        ui.query_one(Button).press()
        await pilot.pause()
        assert len(app.events) == 1
        event = app.events[0]
        assert (event.kind, event.params, event.form_state) == (
            "continue_conversation", {"message": "Queue", "context": "startx!"},
            {"note": "startx!"},
        )
        assert field.value == "start"
        assert "Note: start" in labels(app)


@pytest.mark.asyncio
async def test_panes_and_collapsibles_mount_nested_widgets():
    app = Harness()
    async with app.run_test(size=(100, 35)) as pilot:
        ui = app.query_one(OpenUI)
        await ui.feed('''root = Tabs([TabItem("one", "Overview", [Accordion([AccordionItem("more", "More", [Card([TextContent("evidence")])])])])])
''')
        await ui.finish()
        await pilot.pause()
        assert len(ui.query(TabbedContent)) == 1
        assert len(ui.query(Collapsible)) == 1
        assert "evidence" in labels(app)


@pytest.mark.asyncio
async def test_bundled_demo_and_native_select():
    source = files("textual_openui").joinpath("night_shift.openui").read_text(encoding="utf-8")
    app = Demo(source, delay=0, chunk_size=len(source))
    async with app.run_test(size=(140, 47)) as pilot:
        await app.workers.wait_for_complete()
        await pilot.pause()
        ui = app.query_one(OpenUI)
        assert not ui.errors
        assert ui.query_one(DataTable).row_count == 3
        assert ui.query_one(Select).value == "normal"
        ui.query(Button).first().press()
        await pilot.pause()
        assert "normal" in app.query_one("#events", Static).render().plain
