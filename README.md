# textual-openui

A Python renderer for [OpenUI Lang](https://www.openui.com/docs/openui-lang/specification).
It turns an incoming text stream into native Textual widgets, without a browser
or a JavaScript runtime. Built for the [Burn The Chat](https://www.burnthechat.com/)
Renderer track.

## Run the demo

Requires Python 3.10 or newer. From the repository root:

```sh
python -m venv .venv
source .venv/bin/activate
pip install -e .
textual-openui
```

The offline demo streams a shift dashboard. The preview resolves placeholders as
definitions arrive; its chart and table receive data after their layout appears.
After the stream completes, use **Tab** (or the mouse) to enter a handoff note,
choose a priority, and queue it. The side panel shows the host event without
contacting any service. **Ctrl+R** replays and **Ctrl+Q** quits. Scroll the left
panel if the form is below the fold.

```sh
textual-openui path/to/response.openui --chunk-size 12 --delay 0.1
```

The CLI accepts a file or piped input for local replay. To display a live model
response in an application, mount `OpenUI` and forward text deltas as they arrive:

```python
from textual_openui.renderer import OpenUI

# Mount OpenUI() in a Textual App first, then run this in a worker:
await app.query_one(OpenUI).consume(your_async_iterable_of_text_deltas)
```

Call `feed(str)` and `finish()` directly if the producer is callback-based.
`OpenUI.ActionRequested` bubbles to the host app (handler:
`on_open_ui_action_requested`) with a kind, params, form name and a form-state
snapshot. The renderer never opens links, submits forms to a server, or invokes
tools on its own.

### Optional: live generation

With an OpenUI Gateway key in the `THESYS_API_KEY` environment variable:

```sh
textual-openui --model openai/gpt-5 --live "Show a shift dashboard with an incident table"
```

This uses the [OpenUI Gateway Chat Completions endpoint](https://www.openui.com/docs/gateway/api/chat-completions)
with a small prompt for the supported components. Model output streams into the
same renderer. This is a one-shot preview: the host event panel does not send a
follow-up request. Use the offline demo when no key is available.

## Coverage

| Area | Implemented |
|---|---|
| Syntax | Assignments, explicit `root`, library-root fallback, forward references, last definition wins, positional calls, arrays, objects, strings, numbers, booleans, null, member projection and indexing, operators and ternaries |
| Streaming | Incremental statement parsing, incomplete-tail previews, forward-reference placeholders, in-place text and table updates, final syntax diagnostics |
| State and actions | Local defaults and input bindings; `@Set` and `@Reset`; host messages for `@ToAssistant` and `@OpenUrl`; ordered `Action([...])`; data functions such as `@Filter`, `@Sort`, and `@Each` |
| Layout and rich text | Stack, Card, CardHeader, InlineHeader, TextContent, Text, BoldText, Callout, TextCallout, Separator, MarkDownRenderer, CodeBlock, Tabs, Accordion, Carousel, Steps, and an inline equivalent of Modal |
| Data and charts | Table/Col, EntityList, read-only EditableTable, Tag/TagBlock, Image/ImageBlock/ImageGallery alt text, bar charts, sparklines, categorical breakdowns and a scatter data table |
| Controls | Form, FormControl, Label, Input, TextArea, Button/Buttons/IconButton, Select, RadioGroup, CheckBoxGroup, SwitchGroup and text entry for DatePicker |

Component argument order follows the default `openuiLibrary` at
[`thesysdev/openui@812b3dc`](https://github.com/thesysdev/openui/tree/812b3dc3e113fa48392413faa4cbca8d2e82d9b6/packages/react-ui/src/genui-lib).
This is a subset, not full 1.0 conformance: it accepts raw source rather than
stored messages or fenced prose. Query fallback data renders offline;
tool execution, custom functions/actions, schema validation and form rules are
not implemented. Styling and responsive behavior are terminal adaptations, not
web parity. Unsupported components display a diagnostic in the preview.

## Tests

```sh
pip install -e '.[test]'
pytest
```

Design decisions: [001](docs/adr/001-native-textual.md),
[002](docs/adr/002-incremental-statements.md), and [003](docs/adr/003-reconcile-by-slot.md).
