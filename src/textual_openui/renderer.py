"""An embeddable Textual widget for a stream of OpenUI Lang."""

from __future__ import annotations

from asyncio import Lock
from collections.abc import AsyncIterable
from dataclasses import dataclass, field
from functools import partial
from typing import Callable

from rich.text import Text
from textual.containers import Horizontal, Vertical
from textual.content import Content
from textual.message import Message
from textual.widget import Widget
from textual.widgets import (
    Button, Checkbox, Collapsible, DataTable, Input, Label, Markdown,
    Rule, Select, Sparkline, Static, Switch, TabbedContent, TabPane, TextArea,
)

from .parser import Program, StreamParser
from .runtime import Action, Node, Pending, Runtime, items, member, number, text


def _plain(value):
    return Text(text(value))


def _children(value):
    if isinstance(value, tuple):
        for child in value:
            yield from _children(child)
    elif isinstance(value, (Node, Pending)):
        yield value


def _nodes(value, *names):
    return tuple(node for node in _children(value) if isinstance(node, Node) and node.name in names)


def _cell(value):
    if isinstance(value, Node):
        return text(value.get(1) if value.name == "Text" else value.get(0))
    return text(value)


@dataclass(frozen=True)
class _Plan:
    kind: str
    make: Callable = field(compare=False)
    key: tuple = ()
    children: tuple[_Plan, ...] = ()
    content: object = None


@dataclass
class _Mounted:
    plan: _Plan
    widget: Widget
    children: list[_Mounted] = field(default_factory=list)


class _Table(DataTable):
    def __init__(self, content):
        super().__init__(zebra_stripes=True, cursor_type="row", classes="ou-table")
        self.replace(content)

    def replace(self, content):
        headers, rows = content
        self.clear(columns=True)
        self.add_columns(*map(_plain, headers))
        for row in rows:
            self.add_row(*map(_plain, row))


class _ActionButton(Button):
    def __init__(self, label, variant, action, form):
        super().__init__(_plain(label), variant=variant, compact=True)
        self.plan = action
        self.form = form


class OpenUI(Vertical):
    """Mount this widget and await feed(), finish(), or consume()."""

    DEFAULT_CSS = """
    OpenUI { height: auto; width: 1fr; }
    OpenUI Vertical { height: auto; }
    OpenUI .ou-row { height: auto; }
    OpenUI .ou-row > * { width: 1fr; }
    OpenUI .ou-card { border: round #355369; background: #112331; padding: 0 1; margin-bottom: 1; }
    OpenUI .ou-heading { text-style: bold; color: #a9ebeb; }
    OpenUI .ou-muted { color: #91adbd; }
    OpenUI .ou-text { height: auto; }
    OpenUI .ou-pending { color: #7392a7; text-style: dim; }
    OpenUI .ou-warning { color: #ffbe63; }
    OpenUI .ou-callout { border-left: tall #449eaa; padding: 0 1; margin-bottom: 1; }
    OpenUI .ou-kpi { text-style: bold; color: #ffbe63; }
    OpenUI .ou-field { height: auto; margin-bottom: 1; }
    OpenUI .ou-field > Label { text-style: bold; color: #a9ebeb; }
    OpenUI .ou-table { height: auto; max-height: 12; min-height: 2; }
    OpenUI .ou-chart { height: auto; color: #67dacc; }
    OpenUI Sparkline { height: 2; }
    OpenUI Markdown { height: auto; margin: 0; }
    OpenUI Button { margin-right: 1; }
    OpenUI .ou-actions { height: auto; }
    OpenUI .ou-check { height: auto; }
    OpenUI .ou-check > Label { margin: 1 1 0 0; }
    """

    class ActionRequested(Message):
        """An event the enclosing application can handle without implicit I/O."""

        def __init__(self, kind, params, form_name, form_state):
            super().__init__()
            self.kind = kind
            self.params = params
            self.form_name = form_name
            self.form_state = form_state

    def __init__(self, *, root_component="Stack", **kwargs):
        super().__init__(**kwargs)
        self.root_component = root_component
        self.parser = StreamParser()
        self.program = self.parser.feed("")
        self.state: dict = {}
        self.form_state: dict = {}
        self._defaults: dict = {}
        self._mounted: list[_Mounted] = []
        self._fields: dict[Widget, tuple] = {}
        self._lock = Lock()

    @property
    def errors(self):
        if self.program.streaming:
            return ()
        if Runtime(self.program, self.state).entry(self.root_component) is None:
            return (*self.program.errors, "no-root: no component entry")
        if "root" not in self.program.statements:
            return (*self.program.errors, "no-root: using the library root component")
        return self.program.errors

    async def feed(self, chunk: str) -> None:
        async with self._lock:
            await self._display(self.parser.feed(chunk))

    async def finish(self) -> None:
        async with self._lock:
            await self._display(self.parser.finish())

    async def consume(self, chunks: AsyncIterable[str]) -> None:
        async for chunk in chunks:
            await self.feed(chunk)
        await self.finish()

    async def reset(self) -> None:
        async with self._lock:
            self.parser = StreamParser()
            self.state.clear()
            self.form_state.clear()
            self._defaults.clear()
            await self._display(self.parser.feed(""))

    async def _display(self, program: Program) -> None:
        self.program = program
        self._defaults = Runtime(program).defaults()
        await self._render_tree()

    async def _render_tree(self) -> None:
        state = {**self._defaults, **self.state}
        root = Runtime(self.program, state).entry(self.root_component)
        plans = self._plans(root)
        await self._reconcile(self, self._mounted, plans)

    async def _reconcile(self, parent, mounted, plans):
        for i, plan in enumerate(plans):
            old = mounted[i] if i < len(mounted) else None
            if old is not None and (old.plan.kind, old.plan.key) == (plan.kind, plan.key):
                if old.plan.content != plan.content:
                    if isinstance(old.widget, _Table):
                        row = old.widget.cursor_row
                        old.widget.replace(plan.content)
                        if old.widget.row_count:
                            old.widget.move_cursor(row=min(row, old.widget.row_count - 1))
                    elif isinstance(old.widget, Input):
                        old.widget.value = text(plan.content)
                    elif isinstance(old.widget, TextArea):
                        if old.widget.text != text(plan.content):
                            old.widget.load_text(text(plan.content))
                    elif isinstance(old.widget, Select):
                        content = plan.content
                        choices = {v for _, v in plan.key[-1][0]}
                        old.widget.value = content if isinstance(content, str) and content in choices else Select.NULL
                    elif isinstance(old.widget, (Switch, Checkbox)):
                        old.widget.value = bool(plan.content)
                    elif isinstance(old.widget, Static):
                        old.widget.update(_plain(plan.content))
                await self._reconcile(old.widget, old.children, plan.children)
                old.plan = plan
                continue
            widget = plan.make()
            if old is None:
                await parent.mount(widget)
                mounted.append(_Mounted(plan, widget))
            else:
                await parent.mount(widget, before=old.widget)
                await self._remove(old)
                mounted[i] = _Mounted(plan, widget)
            await self._reconcile(widget, mounted[i].children, plan.children)
        while len(mounted) > len(plans):
            await self._remove(mounted.pop())

    async def _remove(self, mounted):
        for widget in (mounted.widget, *mounted.widget.walk_children()):
            self._fields.pop(widget, None)
        await mounted.widget.remove()

    def _plans(self, value, form=None):
        result = []
        for node in _children(value):
            if isinstance(node, Pending):
                plan = self._line("… " + node.name, "ou-pending") if self.program.streaming else None
            else:
                plan = self._plan(node, form)
            if plan is not None:
                result.append(plan)
        return tuple(result)

    @staticmethod
    def _line(value, cls="ou-text"):
        value = text(value)
        return _Plan("text", lambda: Static(_plain(value), classes=cls), (cls,), content=value)

    @staticmethod
    def _box(kind, children, cls="", horizontal=False):
        container = Horizontal if horizontal else Vertical
        return _Plan(kind, lambda: container(classes=cls), (cls, horizontal), children)

    def _detached(self, plan):
        widget = plan.make()
        for child in plan.children:
            widget.compose_add_child(self._detached(child))
        return widget

    def _tabs(self, name, panes):
        if not panes:
            return None

        def create():
            tabs = TabbedContent()
            for title, plans in panes:
                pane = TabPane(Content.from_text(title), *(self._detached(plan) for plan in plans))
                tabs.compose_add_child(pane)
            return tabs

        return _Plan(name, create, (panes,))

    def _field(self, name, form, binding, kind, default, config, create):
        value = self.state.get(binding, self._defaults.get(binding, default)) if binding else (
            self.form_state.get((form, name), default)
        )
        # Bound controls are not rebuilt when their own event writes the same value.
        key = (form, name, binding, config)
        def construct():
            widget = create(value)
            if name:
                self._fields[widget] = (form, name, binding, kind)
            return widget
        return _Plan(kind, construct, key, content=value)

    def _plan(self, node: Node, form):
        name, get = node.name, node.get
        nested = lambda value: self._plans(value, form)
        line, box = self._line, self._box

        if name in ("Stack", "Card", "Buttons"):
            horizontal = get(2 if name == "Card" else 1) == "row"
            cls = ("ou-card " if name == "Card" else "") + ("ou-row" if horizontal else "")
            if name == "Buttons":
                cls = "ou-actions"
            return box(name, nested(get(0)), cls, horizontal)
        if name in ("TextContent", "Label", "BoldText", "Text"):
            size = text(get(1)) if name == "TextContent" else ""
            cls = "ou-kpi" if "large" in size else "ou-muted" if "small" in size else "ou-text"
            if name == "BoldText":
                cls = "ou-heading"
            return line(get(1 if name == "Text" else 0), cls)
        if name in ("CardHeader", "InlineHeader"):
            return box(name, tuple(line(get(i), cls) for i, cls in enumerate(("ou-heading", "ou-muted"))
                                   if get(i) is not None))
        if name in ("Callout", "TextCallout"):
            if get(3) is False:
                return None
            return box(name, (line(get(1), "ou-heading"), line(get(2), "ou-text")), "ou-callout")
        if name == "Separator":
            return _Plan(name, Rule)
        if name == "MarkDownRenderer":
            value = text(get(0))
            return _Plan(name, lambda: Markdown(value, open_links=False), (value,))
        if name == "CodeBlock":
            value = text(get(1))
            return _Plan(name, lambda: TextArea(value, read_only=True, show_line_numbers=True,
                                                classes="ou-field"), (value,))
        if name == "Table":
            cols = _nodes(get(0), "Col")
            headers = tuple(text(col.get(0)) for col in cols)
            columns = tuple(items(col.get(1)) for col in cols)
            rows = tuple(tuple(_cell(col[row]) if row < len(col) else "" for col in columns)
                         for row in range(max(map(len, columns), default=0)))
            content = (headers, rows)
            return _Plan(name, partial(_Table, content), content=content)
        if name in ("LineChart", "AreaChart", "RadarChart", "BarChart", "HorizontalBarChart",
                    "PieChart", "RadialChart", "SingleStackedBarChart"):
            labels = items(get(0))
            series = _nodes(get(1), "Series")
            datasets = [(text(s.get(0)), items(s.get(1))) for s in series] if series else [
                (name, items(get(1)))
            ]
            children = []
            for label, values in datasets:
                if not values:
                    continue
                nums = tuple(float(number(v)) for v in values)
                children.append(line(label, "ou-heading"))
                if name in ("LineChart", "AreaChart", "RadarChart"):
                    children.append(_Plan("trend", lambda nums=nums: Sparkline(nums), (nums,)))
                    children.append(line("   ".join(text(x) for x in labels), "ou-muted"))
                else:
                    peak = max((abs(v) for v in nums), default=1) or 1
                    for category, value in zip(labels, nums):
                        ratio = abs(value) / peak
                        count = round(ratio * 22) if ratio <= 1 else 0
                        children.append(line(f"{text(category):<9}  {'█' * count:<22}  {text(value)}", "ou-chart"))
            return box(name, tuple(children))
        if name == "ScatterChart":
            rows = tuple((text(series.get(0)), *(text(point.get(i)) for i in range(2)))
                         for series in _nodes(get(0), "ScatterSeries")
                         for point in _nodes(series.get(1), "Point"))
            content = (("Series", "X", "Y"), rows)
            return _Plan(name, partial(_Table, content), content=content)
        if name == "Tabs":
            return self._tabs(name, tuple((text(tab.get(1)), nested(tab.get(2)))
                                          for tab in _nodes(get(0), "TabItem")))
        if name == "Carousel":
            return self._tabs(name, tuple((str(i), nested(page))
                                          for i, page in enumerate(items(get(0)), 1)))
        if name == "Accordion":
            return box(name, nested(get(0)))
        if name == "AccordionItem":
            title = text(get(1))
            children = nested(get(2))
            return _Plan(name, lambda: Collapsible(*(self._detached(child) for child in children),
                                                   title=title), (title, children))
        if name == "Steps":
            return box(name, tuple(line(f"{i:02d}  {text(step.get(0))}  ·  {text(step.get(1))}")
                                   for i, step in enumerate(_nodes(get(0), "StepsItem"), 1)))
        if name == "Form":
            form = text(get(0))
            return box(name, self._plans(get(2), form) + self._plans(get(1), form))
        if name == "FormControl":
            label = text(get(0))
            plans = (_Plan("label", lambda: Label(_plain(label)), (label,)),) + nested(get(1))
            if get(2):
                plans += (line(get(2), "ou-muted"),)
            return box(name, plans, "ou-field")
        if name in ("Button", "IconButton"):
            variant = "primary" if get(3 if name == "IconButton" else 2) == "primary" else "default"
            label, action = text(get(0)), get(2 if name == "IconButton" else 1)
            return _Plan(name, lambda: _ActionButton(label, variant, action, form),
                         (label, variant, action, form))
        if name in ("Input", "TextArea", "DatePicker"):
            field_name = text(get(0))
            at = 3 if name == "DatePicker" else 4
            placeholder = "YYYY-MM-DD" if name == "DatePicker" else text(get(1))
            mode = text(get(2))
            initial = text(get(at))
            create = (lambda value: TextArea(text(value), placeholder=_plain(placeholder), classes="ou-field")
                      ) if name == "TextArea" else (
                          lambda value: Input(text(value), placeholder=placeholder, password=mode == "password",
                                              type="number" if mode == "number" else "text"))
            return self._field(field_name, form, node.binding(at), name, initial, (placeholder, mode), create)
        if name in ("Select", "RadioGroup"):
            is_select = name == "Select"
            options = tuple((text(item.get(1 if is_select else 0)), text(item.get(0 if is_select else 2)))
                            for item in _nodes(get(1), "SelectItem" if is_select else "RadioItem"))
            placeholder = text(get(2, "Select")) if is_select else "Choose one"
            initial = get(4, None if is_select else get(2))

            def create(value):
                valid = {option for _, option in options}
                return Select([(_plain(label), option) for label, option in options], prompt=placeholder,
                              value=value if isinstance(value, str) and value in valid else Select.NULL)

            return self._field(text(get(0)), form, node.binding(4), name, initial, (options, placeholder), create)
        if name in ("SwitchGroup", "CheckBoxGroup"):
            plans = []
            for item in _nodes(get(1), "SwitchItem", "CheckBoxItem"):
                label, key = text(item.get(0)), text(item.get(2))
                binding = node.binding(3)
                field_name = text(get(0))
                values = get(3)
                default = values.get(key, item.get(3, False)) if isinstance(values, dict) else item.get(3, False)
                value = self.form_state.get((form, field_name, key), default) if not binding else default

                def create(label=label, key=key, value=value):
                    if name == "SwitchGroup":
                        widget = Switch(bool(value), animate=False, tooltip=_plain(label))
                    else:
                        widget = Checkbox(_plain(label), value=bool(value), compact=True)
                    self._fields[widget] = (form, field_name, binding, key)
                    return widget

                check = _Plan("check", create, (name, form, field_name, key, label, binding), content=value)
                if name == "SwitchGroup":
                    title = _Plan("label", lambda label=label: Label(_plain(label)), (label,))
                    check = box("switch", (title, check), "ou-check", horizontal=True)
                plans.append(check)
            return box(name, tuple(plans))
        if name in ("Tag", "Icon", "TagBlock"):
            labels = items(get(0)) if name == "TagBlock" else (get(0),)
            return line("  ".join(f"‹ {text(label)} ›" for label in labels), "ou-kpi")
        if name in ("Image", "ImageBlock"):
            alt = get(0 if name == "Image" else 1, "Image")
            return line(f"▧  {text(alt)}", "ou-muted")
        if name == "ImageGallery":
            return box(name, tuple(line(f"▧  {text(member(image, 'alt') or 'Image')}", "ou-muted")
                                   for image in items(get(0))))
        if name == "Modal":
            if get(1) is not True:
                return None
            return box(name, (line(get(0), "ou-heading"), *nested(get(2))), "ou-card")
        if name == "EntityList":
            rows = (get(2), *items(get(0)), get(3))
            return box(name, tuple(line(f"{_cell(member(row, 'left'))}  ·  {_cell(member(row, 'right'))}")
                                   for row in rows if isinstance(row, dict)))
        if name == "EditableTable":
            columns = tuple(text(member(col, "header")) for col in items(get(1)))
            rows = tuple(tuple(_cell(value) for value in items(member(row, "values")))
                         for row in items(get(2)))
            content = (columns, tuple((row + ("",) * len(columns))[:len(columns)] for row in rows))
            return _Plan(name, partial(_Table, content), content=content)
        return line(f"Unsupported component: {name}", "ou-warning")

    async def _change(self, widget, value):
        if not widget.is_mounted or widget not in self._fields:
            return
        form, name, binding, kind = self._fields[widget]
        if isinstance(widget, (Switch, Checkbox)):
            if binding:
                original = self.state.get(binding, self._defaults.get(binding))
                group = dict(original) if isinstance(original, dict) else {}
                if group.get(kind, False) == value:
                    return
                group[kind] = value
                self.state[binding] = group
            self.form_state[form, name, kind] = value
        elif binding:
            if value == self.state.get(binding, self._defaults.get(binding)):
                return
            self.state[binding] = value
        else:
            self.form_state[form, name] = value
        if binding:
            await self._render_tree()

    async def on_input_changed(self, message: Input.Changed):
        async with self._lock:
            await self._change(message.input, message.value)

    async def on_text_area_changed(self, message: TextArea.Changed):
        async with self._lock:
            await self._change(message.text_area, message.text_area.text)

    async def on_select_changed(self, message: Select.Changed):
        async with self._lock:
            await self._change(message.select, None if message.value is Select.NULL else message.value)

    async def on_switch_changed(self, message: Switch.Changed):
        async with self._lock:
            await self._change(message.switch, message.value)

    async def on_checkbox_changed(self, message: Checkbox.Changed):
        async with self._lock:
            await self._change(message.checkbox, message.value)

    def _snapshot_form(self, form):
        result = {}
        for key, value in self.form_state.items():
            if key[0] != form:
                continue
            if len(key) == 3:
                result.setdefault(key[1], {})[key[2]] = value
            else:
                result[key[1]] = value
        for widget, (scope, name, binding, field_type) in self._fields.items():
            if scope != form:
                continue
            values = {**self._defaults, **self.state}
            if isinstance(widget, (Switch, Checkbox)):
                group = values.get(binding) if binding else None
                result.setdefault(name, {})[field_type] = (
                    group.get(field_type, widget.value) if isinstance(group, dict) else widget.value
                )
            elif binding:
                result[name] = values.get(binding)
            elif isinstance(widget, TextArea):
                result[name] = widget.text
            else:
                result[name] = None if widget.value is Select.NULL else widget.value
        return result

    async def on_button_pressed(self, message: Button.Pressed):
        button = message.button
        if not isinstance(button, _ActionButton):
            return
        message.stop()
        async with self._lock:
            if self.program.streaming:
                return
            if isinstance(button.plan, Action):
                self._execute(button.plan, button.form)
            elif button.plan is None:
                self._emit("continue_conversation", {"message": str(button.label)}, button.form)
            await self._render_tree()

    def _emit(self, kind, params, form):
        self.post_message(self.ActionRequested(kind, params, form, self._snapshot_form(form)))

    def _execute(self, action, form):
        runtime = Runtime(self.program, {**self._defaults, **self.state})
        evaluate = lambda expr: runtime.evaluate(expr, action.scope)
        name, args = action.name, action.args
        if name == "Action":
            steps = evaluate(args[0]) if args else ()
            for step in items(steps):
                if isinstance(step, Action):
                    self._execute(step, form)
        elif name == "@Set" and len(args) == 2:
            target, value = args
            if target.kind == "ref" and target.value in self._defaults:
                self.state[target.value] = evaluate(value)
        elif name == "@Reset":
            for target in args:
                if target.kind == "ref":
                    self.state.pop(target.value, None)
        elif name == "@ToAssistant" and args and isinstance(message := evaluate(args[0]), str):
            params = {"message": message}
            if len(args) > 1 and (context := evaluate(args[1])) is not None:
                params["context"] = context
            self._emit("continue_conversation", params, form)
        elif name == "@OpenUrl" and args and isinstance(url := evaluate(args[0]), str):
            self._emit("open_url", {"url": url}, form)
