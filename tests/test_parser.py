import pytest

from textual_openui.parser import Expr, StreamParser, parse


def test_forward_reference_and_partial_string():
    stream = StreamParser()
    program = stream.feed("root = Stack([intro")
    assert program.entry() == Expr("call", "Stack", (Expr("list", args=(Expr("ref", "intro"),)),))
    preview = stream.feed('])\nintro = TextContent("First')
    assert preview.statements["intro"].args[0].value == "First"
    assert "intro" not in program.statements
    stream.feed(' light")')
    assert stream.finish().statements["intro"].args[0].value == "First light"


SOURCE = '''// a comment with } and " characters
$limit = 3
root = $limit > 2 ? page : alternative
page = Stack([
  heading, Table([Col("Status", records.status)]), // at-the-tail )
  Button("Read", Action([@Set($limit, 1), @ToAssistant("Go")]))
])
heading = TextContent("Line\\n\\"quote\\" \\u2605")
records = [{status: true}, {"status": null}]
heading = TextContent("Last wins", "large-heavy")
alternative = TextContent("Else")
'''


@pytest.mark.parametrize("size", [1, 3, 12, 1024])
def test_chunk_partition_is_invariant(size):
    stream = StreamParser()
    for i in range(0, len(SOURCE), size):
        stream.feed(SOURCE[i:i + size])
    assert stream.finish() == parse(SOURCE)
    assert not stream.finish().errors
    assert stream.finish().statements["heading"].args[0].value == "Last wins"


def test_fallback_and_explicit_root():
    assert parse('first = TextContent("Not root")\npage = Stack([])').entry().value == "Stack"
    assert parse('page = Stack([])\nroot = first\nfirst = TextContent("Root")').entry().value == "first"
    assert parse('first = TextContent("Not root")').entry() is None


def test_final_parse_never_commits_recovered_input():
    stream = StreamParser()
    stream.feed('root = Stack([])\nroot = TextContent("Preview')
    assert stream.feed("").entry().value == "TextContent"
    assert stream.finish().entry().value == "Stack"
    assert stream.finish().errors == ("line 2: unterminated string",)
    with pytest.raises(RuntimeError):
        stream.feed('")')


def test_dangling_escape_and_invalid_line_recovery():
    stream = StreamParser()
    stream.feed("garbage\n")
    assert stream.feed('root = TextContent("A\\u2').entry().args[0].value == "A"
    stream.feed('605")')
    result = stream.finish()
    assert result.entry().args[0].value == "A★"
    assert result.errors == ("line 1: expected =, got end",)
