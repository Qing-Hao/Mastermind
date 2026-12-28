import glob
import os
import random

import pytest

from app import markdown
from app.markdown import (
    MERMAID_CLASS,
    SpliceRefused,
    add_label,
    answer_label,
    label_groups,
    document_blocks,
    find_table,
    join_blocks,
    parse_table,
    render_block,
    same_cell,
    serialise_table,
    splice_blocks,
    split_blocks,
    write_cells,
)

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# The committed template plus whatever real sprint files are on disk. `sprints/`
# is gitignored, so a fresh clone has none and this collapses to the template --
# which is why the awkward syntax below is in a fixture of its own as well.
# Read-only: no test here writes into either directory.
CORPUS = [os.path.join(REPO_ROOT, "templates", "sprint.md")]
CORPUS += sorted(glob.glob(os.path.join(REPO_ROOT, "sprints", "*.md")))

# Every construct the sprint template and its filled example between them use,
# plus the ones that break a naive splitter: a fence containing both a rule and
# a pipe row, a `---` that is really a setext underline, and an HTML island.
AWKWARD = """Underlined heading
==================

A paragraph that runs
over two lines.
- [ ] a task list interrupting it with no blank line
- [x] and its second item

- top
  - nested
    - deeper

    still the same list, after a blank line
- second top-level item

> quoted
> over two lines

```text
---
| not | a | table |
```

<!-- a comment
spanning lines -->

<details>
<summary>Reference</summary>

Inner paragraph, parsed as markdown in its own right.

</details>

| Cell | With a pipe |
|---|---:|
| x \\| y | z |

---

Trailing paragraph, no newline at the end of the file."""


def grid(raw):
    """`parse_table`, asserting it found one. Keeps the tests below subscriptable."""
    table = parse_table(raw)
    assert table is not None
    return table


@pytest.mark.parametrize("path", CORPUS, ids=[os.path.basename(p) for p in CORPUS])
def test_corpus_round_trips_byte_for_byte(path):
    with open(path, encoding="utf-8", newline="") as handle:
        text = handle.read()
    assert join_blocks(split_blocks(text)) == text


def test_awkward_fixture_round_trips_byte_for_byte():
    assert join_blocks(split_blocks(AWKWARD)) == AWKWARD


def test_crlf_line_endings_survive():
    text = AWKWARD.replace("\n", "\r\n")
    assert join_blocks(split_blocks(text)) == text


def test_empty_document_has_no_blocks():
    assert split_blocks("") == []
    assert join_blocks([]) == ""


def test_whitespace_only_document_is_kept():
    assert join_blocks(split_blocks("\n\n")) == "\n\n"


def test_leading_blank_lines_ride_on_the_first_block():
    blocks = split_blocks("\n\n# Heading\n")
    assert len(blocks) == 1
    assert blocks[0]["raw"] == "\n\n# Heading"


def test_gap_records_a_missing_blank_line():
    # The template writes a bold deliverable heading directly above its task
    # list. Joining blocks with a blank line would insert one here.
    blocks = split_blocks("**Deliverable**\n- [ ] task\n\n## Next\n")
    assert [block["type"] for block in blocks] == ["paragraph", "list", "heading"]
    assert [block["gap"] for block in blocks] == ["\n", "\n\n", "\n"]


def test_block_types_and_order_of_the_awkward_fixture():
    types = [block["type"] for block in split_blocks(AWKWARD)]
    assert types == [
        "heading",  # setext, not a paragraph followed by a rule
        "paragraph",
        "list",  # the task list that interrupted it
        "list",  # nested, carried on across a blank line by its indent
        "quote",
        "code",
        "html",  # the comment
        "html",  # <details> + <summary>
        "paragraph",  # inner content still parses as markdown
        "html",  # </details>
        "table",
        "rule",
        "paragraph",
    ]


def test_index_counts_from_zero_in_document_order():
    blocks = split_blocks(AWKWARD)
    assert [block["index"] for block in blocks] == list(range(len(blocks)))


def test_fence_swallows_rules_and_pipe_rows():
    blocks = split_blocks("```text\n---\n| not | a | table |\n```\n")
    assert len(blocks) == 1
    assert blocks[0]["type"] == "code"
    assert "| not | a | table |" in blocks[0]["raw"]


def test_unclosed_fence_runs_to_the_end_of_the_file():
    blocks = split_blocks("```\nstill open\n")
    assert [block["type"] for block in blocks] == ["code"]


def test_rule_is_a_rule_when_it_does_not_underline_anything():
    blocks = split_blocks("A paragraph.\n\n---\n\nAnother.\n")
    assert [block["type"] for block in blocks] == ["paragraph", "rule", "paragraph"]


def test_table_needs_a_delimiter_row():
    blocks = split_blocks("| a | b |\n| c | d |\n")
    assert [block["type"] for block in blocks] == ["paragraph"]


def test_table_needs_the_delimiter_to_match_the_header_width():
    # GFM's rule, and worth keeping: a mismatched row means the pipes are text.
    blocks = split_blocks("| a | b |\n|---|---|---|\n| c | d |\n")
    assert [block["type"] for block in blocks] == ["paragraph"]


def test_a_block_with_no_table_has_no_table_key():
    for block in split_blocks("# Heading\n\nA paragraph with a | pipe in it.\n"):
        assert "table" not in block


def test_table_block_carries_its_grid():
    block = split_blocks("| a | b |\n|---|---:|\n| c | d |\n")[0]
    assert block["type"] == "table"
    assert block["table"] == {
        "head": ["a", "b"],
        "align": ["", "right"],
        "rows": [["c", "d"]],
    }


def test_empty_header_cells_still_make_a_table():
    # The template's baseline table has a headerless first row.
    block = split_blocks("| | |\n|---|---|\n| Baseline | 20 |\n")[0]
    assert block["type"] == "table"
    assert block["table"]["head"] == ["", ""]


def test_parse_table_returns_none_for_prose():
    assert parse_table("Just a paragraph.") is None


def test_parse_table_keeps_an_escaped_pipe_inside_the_cell():
    assert grid("| a | b |\n|---|---|\n| x \\| y | z |")["rows"] == [["x \\| y", "z"]]


def test_serialise_table_pads_a_ragged_grid():
    written = serialise_table(
        {
            "head": ["Person", "Days"],
            "align": ["", ""],
            "rows": [["@qh", "10"], ["@sam", "10"], ["**Total**", "20"]],
        }
    )
    assert written == (
        "| Person    | Days |\n"
        "| --------- | ---- |\n"
        "| @qh       | 10   |\n"
        "| @sam      | 10   |\n"
        "| **Total** | 20   |"
    )


def test_serialise_table_pads_a_cell_to_its_column_side():
    # A right-aligned column is what you write when the numbers should line up,
    # so they line up in the file too, not only on screen.
    written = serialise_table(
        {"head": ["Task", "Pts"], "align": ["", "right"], "rows": [["Ship it", "5"]]}
    )
    assert written.splitlines() == [
        "| Task    | Pts |",
        "| ------- | --: |",
        "| Ship it |   5 |",
    ]


def test_serialise_table_centres_a_centred_column():
    written = serialise_table({"head": ["Owner"], "align": ["center"], "rows": [["@qh"]]})
    assert written.splitlines()[2] == "|  @qh  |"


def test_serialise_table_is_idempotent():
    once = serialise_table(grid("| a | bbbbb |\n|---|---|\n| cc | d |"))
    assert serialise_table(grid(once)) == once


def test_alignment_markers_survive_a_parse_and_serialise_cycle():
    raw = "| a | b | c | d |\n|:---|---:|:---:|---|\n| 1 | 2 | 3 | 4 |"
    assert grid(serialise_table(grid(raw)))["align"] == ["left", "right", "center", ""]


def test_serialise_table_writes_columns_at_least_three_wide():
    written = serialise_table({"head": ["", ""], "align": ["", ""], "rows": [["a", "b"]]})
    assert written.splitlines()[1] == "| --- | --- |"


def test_serialise_table_escapes_a_pipe_typed_into_a_cell():
    # A grid edit can put a bare pipe in a cell; writing it unescaped would
    # split the cell in two the next time the file is read.
    written = serialise_table({"head": ["a"], "align": [""], "rows": [["x | y"]]})
    assert "x \\| y" in written
    assert grid(written)["rows"] == [["x \\| y"]]


def test_serialise_table_grows_to_its_widest_row():
    written = serialise_table({"head": ["a"], "align": [""], "rows": [["b", "c"]]})
    assert written.splitlines()[0] == "| a   |     |"
    assert grid(written)["rows"] == [["b", "c"]]


def test_serialise_table_writes_a_newline_in_a_cell_as_a_break():
    # A newline inside a pipe row *is* a new row, so a multi-line cell has to
    # reach the file as `<br>` or it splits the table. Still three lines.
    written = serialise_table({"head": ["a"], "align": [""], "rows": [["x\ny"]]})
    assert len(written.splitlines()) == 3
    assert written.splitlines()[2] == "| x<br>y |"
    assert grid(written)["rows"] == [["x<br>y"]]


def test_serialise_table_writes_one_break_for_a_crlf_cell():
    written = serialise_table({"head": ["a"], "align": [""], "rows": [["x\r\ny"]]})
    assert grid(written)["rows"] == [["x<br>y"]]


def test_serialise_table_escapes_a_pipe_and_a_newline_in_one_cell():
    written = serialise_table({"head": ["a"], "align": [""], "rows": [["x | y\nz"]]})
    assert grid(written)["rows"] == [["x \\| y<br>z"]]


def test_serialise_table_leaves_a_break_alone_on_the_way_back():
    # The cell the frontend hands back already holds `<br>` for any line it did
    # not change, so a save must not double it up into `&lt;br&gt;` or a second
    # break. This is what keeps an untouched multi-line cell byte-stable.
    once = serialise_table({"head": ["a"], "align": [""], "rows": [["x\ny"]]})
    assert serialise_table(grid(once)) == once


def test_a_ticked_cell_line_is_ordinary_text_to_this_module():
    # The grid draws `☐`/`☑` and a hand-typed `- [ ]` as checkboxes, and that is
    # entirely a frontend affair: nothing here recognises a marker, counts one or
    # rewrites one. A multi-line checklist in a cell is one cell of text.
    written = serialise_table(
        {"head": ["Steps"], "align": [""], "rows": [["☑ schema\n- [ ] backfill"]]}
    )
    assert grid(written)["rows"] == [["☑ schema<br>- [ ] backfill"]]
    assert serialise_table(grid(written)) == written


def test_inline_markup_in_a_cell_is_written_exactly_as_typed():
    # The grid draws bold, italic, code and a link in a cell; that is a frontend
    # affair and nothing here escapes, normalises or rewrites a marker. If this
    # ever fails, the grid and the file have stopped agreeing about the source.
    cell = "**bold** *it* `code` [docs](https://example.test)"
    written = serialise_table({"head": ["a"], "align": [""], "rows": [[cell]]})
    assert grid(written)["rows"] == [[cell]]


def test_a_cell_holding_a_break_survives_the_round_trip():
    # The gate, on the construct this feature writes: a `<br>` in a cell is
    # ordinary text to the splitter, so the file comes back byte for byte.
    text = "| a   | b      |\n| --- | ------ |\n| x   | y<br>z |\n"
    assert join_blocks(split_blocks(text)) == text


def test_raw_html_survives_rendering():
    # A sprint file wraps deliverable headings in <u> and hides reference
    # material in <details>, so html=True is load-bearing rather than lax. The
    # template carried both until it was replaced on 2026-08-18; the files
    # written from it still may, and this is the guarantee they rely on.
    assert "<u>Project</u>" in render_block({"raw": "**<u>Project</u>**"})
    assert render_block({"raw": "<details>\n<summary>Filled example</summary>"}).startswith(
        "<details>"
    )


def test_gfm_tables_and_strikethrough_render():
    html = render_block({"raw": "| a | b |\n|---|---:|\n| c | d |"})
    assert "<table>" in html
    assert 'style="text-align:right"' in html
    assert "<s>gone</s>" in render_block({"raw": "~~gone~~"})


def test_task_list_renders_as_checkboxes():
    html = render_block({"raw": "- [ ] todo\n- [x] done"})
    assert html.count("<input") == 2
    assert 'checked="checked"' in html


def test_checkboxes_are_not_disabled():
    """Ticking one rewrites the block's markdown, so it has to be pressable.

    The plugin disables them by default. Asserted rather than left to the
    configuration, because a disabled checkbox fails silently -- it looks right
    and simply does not respond.
    """
    assert "disabled" not in render_block({"raw": "- [ ] todo"})


def test_mermaid_fence_is_marked_and_its_source_preserved():
    html = render_block({"raw": "```mermaid\ngraph TD\n  a-->b\n```"})
    assert f'class="{MERMAID_CLASS}"' in html
    assert "graph TD" in html
    # Drawing it is the frontend's job -- nothing here emits SVG.
    assert "<svg" not in html


def test_other_fences_render_normally():
    html = render_block({"raw": "```text\nhello\n```"})
    assert MERMAID_CLASS not in html
    assert "language-text" in html


def test_rendering_never_mutates_raw():
    block = {"raw": "| a | b |\n|---|---|\n| c | d |"}
    before = block["raw"]
    render_block(block)
    assert block["raw"] == before


def test_document_blocks_attaches_html_to_every_block():
    blocks = document_blocks(AWKWARD)
    assert all(block["html"] for block in blocks)
    assert join_blocks(blocks) == AWKWARD


@pytest.mark.parametrize("path", CORPUS, ids=[os.path.basename(p) for p in CORPUS])
def test_every_block_in_the_corpus_renders(path):
    with open(path, encoding="utf-8", newline="") as handle:
        blocks = document_blocks(handle.read())
    for block in blocks:
        assert block["html"], f'{block["type"]} block {block["index"]} rendered to nothing'


def test_join_blocks_falls_back_to_a_blank_line_for_a_new_block():
    # The frontend inserts a block that never came from a file, so it has no gap.
    assert join_blocks([{"type": "paragraph", "raw": "one"}, {"type": "paragraph", "raw": "two"}]) == (
        "one\n\ntwo\n\n"
    )


# --- splicing a run of blocks -------------------------------------------------
#
# The round trip is the gate here too: replacing a block with itself must give
# the file back byte for byte, and a real splice must leave every byte outside
# the run it replaced alone.

TWO_BLOCKS = "one\n\ntwo\n"


def spliced(text, at, expect, blocks):
    """`splice_blocks`, keeping only the text. The index has its own tests."""
    return splice_blocks(text, at, expect, blocks)[0]


def refusal(text, at, expect, blocks):
    with pytest.raises(SpliceRefused) as raised:
        splice_blocks(text, at, expect, blocks)
    return raised.value


@pytest.mark.parametrize("path", CORPUS, ids=[os.path.basename(p) for p in CORPUS])
def test_replacing_any_corpus_block_with_itself_is_byte_for_byte(path):
    with open(path, encoding="utf-8", newline="") as handle:
        text = handle.read()
    for block in split_blocks(text):
        same = [{"raw": block["raw"], "gap": block["gap"]}]
        assert spliced(text, block["index"], [block["raw"]], same) == text


@pytest.mark.parametrize("text", [AWKWARD, AWKWARD.replace("\n", "\r\n")], ids=["lf", "crlf"])
def test_replacing_any_block_with_itself_survives_either_line_ending(text):
    for block in split_blocks(text):
        same = [{"raw": block["raw"], "gap": block["gap"]}]
        assert spliced(text, block["index"], [block["raw"]], same) == text


def test_replacing_a_run_with_itself_is_byte_for_byte_at_every_width():
    """Random runs, not only single blocks: nothing lost, no separator invented."""
    blocks = split_blocks(AWKWARD)
    generator = random.Random(20260820)
    for _ in range(200):
        at = generator.randrange(len(blocks))
        width = generator.randint(1, len(blocks) - at)
        run = blocks[at:at + width]
        same = [{"raw": block["raw"], "gap": block["gap"]} for block in run]
        assert spliced(AWKWARD, at, [block["raw"] for block in run], same) == AWKWARD


def test_a_splice_leaves_every_byte_outside_the_run_alone():
    text = AWKWARD
    blocks = split_blocks(text)
    target = blocks[4]
    before = join_blocks(blocks[:4])
    after = join_blocks(blocks[5:])

    result = spliced(text, 4, [target["raw"]], [{"raw": "> replaced", "gap": target["gap"]}])
    assert result == before + "> replaced" + target["gap"] + after


def test_the_run_at_at_is_used_when_it_matches():
    assert spliced(TWO_BLOCKS, 1, ["two"], [{"raw": "second"}]) == "one\n\nsecond\n"


def test_a_block_that_moved_is_still_found():
    """Someone inserted a heading above you. Your write lands on your block."""
    moved = "# Heading\n\none\n\ntwo\n"
    # `at` is 1, which is where "one" used to be -- "two" is now at 2.
    assert spliced(moved, 1, ["two"], [{"raw": "second"}]) == "# Heading\n\none\n\nsecond\n"


def test_the_index_returned_is_where_the_splice_landed():
    moved = "# Heading\n\none\n\ntwo\n"
    assert splice_blocks(moved, 1, ["two"], [{"raw": "second"}])[1] == 2
    assert splice_blocks(TWO_BLOCKS, 0, ["one"], [{"raw": "first"}])[1] == 0


def test_a_block_that_changed_is_refused():
    assert refusal(TWO_BLOCKS, 1, ["three"], [{"raw": "x"}]).reason == "gone"


def test_two_identical_blocks_are_refused_rather_than_guessed_at():
    # `at` points at neither, so there is nothing to choose between them.
    text = "- \n\nmiddle\n\n- \n"
    assert refusal(text, 1, ["- "], [{"raw": "- done"}]).reason == "ambiguous"


def test_at_chooses_between_two_identical_blocks():
    text = "- \n\nmiddle\n\n- \n"
    assert spliced(text, 2, ["- "], [{"raw": "- done"}]) == "- \n\nmiddle\n\n- done\n"


def test_an_insert_names_no_block_and_lands_at_at():
    assert spliced(TWO_BLOCKS, 1, [], [{"raw": "mid"}]) == "one\n\nmid\n\ntwo\n"


def test_an_insert_anchored_past_the_end_is_refused():
    assert refusal(TWO_BLOCKS, 9, [], [{"raw": "mid"}]).reason == "out of range"


def test_an_empty_block_list_deletes_the_run():
    assert spliced(TWO_BLOCKS, 0, ["one"], []) == "two\n"


def test_one_block_splits_into_two_and_two_merge_into_one():
    split = spliced(TWO_BLOCKS, 1, ["two"], [{"raw": "two"}, {"raw": "three"}])
    assert split == "one\n\ntwo\n\nthree\n"
    assert spliced(split, 0, ["one", "two"], [{"raw": "one two"}]) == "one two\n\nthree\n"


def test_a_replacement_that_names_no_gap_keeps_the_one_the_run_had():
    # The template writes a bold heading directly above its list, with no blank
    # line. A client that forgets the gap must not reflow that.
    text = "**Deliverable**\n- [ ] task\n\n## Next\n"
    assert spliced(text, 0, ["**Deliverable**"], [{"raw": "**Renamed**"}]) == (
        "**Renamed**\n- [ ] task\n\n## Next\n"
    )


def test_a_named_gap_wins_over_the_one_the_run_had():
    assert spliced(TWO_BLOCKS, 0, ["one"], [{"raw": "one", "gap": "\n"}]) == "one\ntwo\n"


def test_a_trailing_newline_on_raw_counts_as_naming_the_gap():
    assert spliced(TWO_BLOCKS, 0, ["one"], [{"raw": "one\n"}]) == "one\ntwo\n"


def test_appending_keeps_the_file_ending_it_had():
    # AWKWARD ends without a newline, and appending must not invent one.
    blocks = split_blocks(AWKWARD)
    result = spliced(AWKWARD, len(blocks), [], [{"raw": "Appended."}])
    assert result == AWKWARD + "\n\nAppended."


def test_deleting_the_last_block_moves_the_ending_back_one_block():
    assert spliced(TWO_BLOCKS, 1, ["two"], []) == "one\n"


def test_splicing_into_an_empty_document_starts_it():
    assert spliced("", 0, [], [{"raw": "# Sprint 1"}]) == "# Sprint 1\n\n"


# --- writing single cells -----------------------------------------------------
#
# One door finer than a splice: the cell carries the text it believes it is
# replacing, so two people in two cells of one table are two writes rather than
# a conflict. The refusal is per cell and never half-applies a grid.

CAPACITY = """| Person | Days | Notes    |
| ------ | ---: | -------- |
| @qh    |   10 | on leave |
| @sam   |    8 |          |
"""


def parsed(raw):
    """The parsed table, asserted to be one -- `parse_table` answers None otherwise."""
    table = parse_table(raw)
    assert table is not None
    return table


def capacity():
    return parsed(CAPACITY.rstrip("\n"))


def cell(r, c, expect, text):
    return {"r": r, "c": c, "expect": expect, "text": text}


def test_a_cell_write_changes_that_cell_and_nothing_else():
    written = write_cells(capacity(), [cell(0, 1, "10", "12")])
    assert written["rows"] == [["@qh", "12", "on leave"], ["@sam", "8", ""]]
    assert written["head"] == ["Person", "Days", "Notes"]
    assert written["align"] == ["", "right", ""]


def test_two_cells_of_one_table_are_written_together():
    written = write_cells(capacity(), [cell(0, 1, "10", "12"), cell(1, 2, "", "back Tue")])
    assert written["rows"] == [["@qh", "12", "on leave"], ["@sam", "8", "back Tue"]]


def test_the_header_row_is_written_as_row_minus_one():
    written = write_cells(capacity(), [cell(-1, 2, "Notes", "Comment")])
    assert written["head"] == ["Person", "Days", "Comment"]


def test_the_grid_the_write_was_given_is_left_alone():
    """A refusal must not half-apply, and neither must a success."""
    grid = capacity()
    write_cells(grid, [cell(0, 1, "10", "12")])
    assert grid["rows"][0] == ["@qh", "10", "on leave"]


def test_a_cell_that_moved_is_refused_by_name():
    with pytest.raises(SpliceRefused) as refused:
        write_cells(capacity(), [cell(0, 1, "9", "12")])
    assert refused.value.reason == "stale"
    assert "Column 2 of row 1" in refused.value.detail


def test_one_stale_cell_refuses_the_whole_write():
    """Half a grid is a table nobody asked for, so none of it lands."""
    grid = capacity()
    with pytest.raises(SpliceRefused):
        write_cells(grid, [cell(0, 1, "10", "12"), cell(1, 1, "9", "6")])
    assert grid["rows"] == [["@qh", "10", "on leave"], ["@sam", "8", ""]]


def test_a_cell_off_the_end_of_the_grid_is_refused():
    with pytest.raises(SpliceRefused) as refused:
        write_cells(capacity(), [cell(7, 0, "", "x")])
    assert refused.value.reason == "out of range"


def test_a_cell_compares_as_the_file_spells_it():
    """The editor sends a real newline and a bare pipe; the file holds neither."""
    table = parsed("| Notes            |\n| ---------------- |\n| one<br>two \\| ok |")
    written = write_cells(table, [cell(0, 0, "one\ntwo | ok", "done")])
    assert written["rows"] == [["done"]]


def test_same_cell_reads_both_spellings_of_one_value():
    assert same_cell("one<br>two", "one\ntwo")
    assert same_cell("a \\| b", "a | b")
    assert not same_cell("one", "two")


TWO_TABLES = """| Person | Days |
| ------ | ---- |
| @qh    | 10   |

Text between them.

| Risk  | Owner |
| ----- | ----- |
| Scope | @sam  |
"""


def test_a_table_is_found_by_its_header_when_it_has_moved():
    blocks = split_blocks(TWO_TABLES)
    # The caller believes the risk table is block 0; it is block 2.
    assert find_table(blocks, 0, ["Risk", "Owner"]) == 2


def test_the_named_position_wins_when_it_matches():
    blocks = split_blocks(TWO_TABLES)
    assert find_table(blocks, 0, ["Person", "Days"]) == 0


def test_a_table_that_is_gone_is_refused():
    blocks = split_blocks(TWO_TABLES)
    with pytest.raises(SpliceRefused) as refused:
        find_table(blocks, 0, ["Nothing", "Here"])
    assert refused.value.reason == "gone"


def test_two_tables_with_one_header_are_refused_rather_than_guessed_at():
    blocks = split_blocks(TWO_TABLES + "\n" + TWO_TABLES.partition("\n\n")[0] + "\n")
    with pytest.raises(SpliceRefused) as refused:
        find_table(blocks, 9, ["Person", "Days"])
    assert refused.value.reason == "ambiguous"


def test_a_written_cell_survives_the_round_trip_to_markdown():
    written = write_cells(capacity(), [cell(1, 2, "", "back Tue")])
    assert parsed(serialise_table(written))["rows"][1] == ["@sam", "8", "back Tue"]


# --- a Total row -------------------------------------------------------------
#
# The last row, labelled `**Total**`, adds up every column whose Total cell holds
# a number. Which columns that is lives in the file, never in a column name.

WORK = """| Work      | SP  | Actual |
| --------- | --: | ------ |
| SSO       |   5 | 4d     |
| Deploy    |   3 | 2d     |
| Restore   | TBD |        |
| Runbook   |   2 | 1      |
| **Total** |   0 |        |"""


def work(total_sp="0", total_actual=""):
    table = parsed(WORK)
    table["rows"][-1] = ["**Total**", total_sp, total_actual]
    return table


def test_a_total_row_sums_only_the_columns_holding_a_number():
    assert markdown.apply_totals(work())["rows"][-1] == ["**Total**", "10", ""]


def test_a_total_skips_what_is_not_a_number_and_counts_it():
    assert markdown.column_total(work(), 1) == ("10", 1)
    assert markdown.column_total(work(), 2) == ("1", 2)


def test_a_total_cell_holding_text_is_left_alone():
    assert markdown.apply_totals(work("~8"))["rows"][-1][1] == "~8"


def test_a_total_adds_decimals_exactly():
    table = parsed("| a   | n   |\n| --- | --- |\n| x   | 2.5 |\n| y   | 1   |\n| **Total** | 0 |")
    assert markdown.apply_totals(table)["rows"][-1][1] == "3.5"
    table = parsed("| a   | n   |\n| --- | --- |\n| x   | 0.1 |\n| y   | 0.2 |\n| **Total** | 0 |")
    assert markdown.apply_totals(table)["rows"][-1][1] == "0.3"


def test_a_plain_total_label_is_an_ordinary_row():
    """Remove Total format writes `Total`, and what it leaves is just text."""
    table = work("99")
    table["rows"][-1][0] = "Total"
    assert markdown.total_row(table) is None
    assert markdown.apply_totals(table)["rows"][-1] == ["Total", "99", ""]


def test_a_total_row_above_the_last_is_an_ordinary_row():
    table = work("99")
    table["rows"].append(["Later", "1", ""])
    assert markdown.total_row(table) is None
    assert markdown.apply_totals(table)["rows"][-2][1] == "99"


def test_the_label_is_read_whatever_its_case():
    table = work("0")
    table["rows"][-1][0] = "**TOTAL**"
    assert markdown.total_row(table) == 4


def test_apply_totals_leaves_the_grid_it_was_given_alone():
    table = work("0")
    markdown.apply_totals(table)
    assert table["rows"][-1][1] == "0"


def test_serialise_table_writes_the_real_sum_over_a_stale_one():
    """Someone typed 99 over the total in a text editor; the next write mends it."""
    assert parsed(serialise_table(work("99")))["rows"][-1] == ["**Total**", "10", ""]


def test_a_total_cell_is_guarded_on_being_a_sum_not_on_its_value():
    """The value is derived and moves with every other write, so quoting it is noise."""
    written = write_cells(work("10"), [cell(4, 1, "12", "")])
    assert written["rows"][-1][1] == ""


def test_switching_a_total_cell_on_is_still_refused_if_somebody_switched_it_off():
    with pytest.raises(SpliceRefused):
        write_cells(work(""), [cell(4, 1, "10", "")])


# --- comparing two versions of a document ------------------------------------


def kinds(rows):
    return [row["kind"] for row in rows]


def test_an_unchanged_document_is_all_context():
    rows = markdown.diff_lines("one\ntwo\n", "one\ntwo\n")
    assert kinds(rows) == ["same", "same"]
    assert markdown.diff_tally(rows) == {"added": 0, "dropped": 0}


def test_a_changed_line_reads_as_the_old_one_above_the_new_one():
    rows = markdown.diff_lines("one\ntwo\n", "one\nTWO\n")
    assert kinds(rows) == ["same", "drop", "add"]
    assert rows[1]["text"] == "two"
    assert rows[2]["text"] == "TWO"
    assert markdown.diff_tally(rows) == {"added": 1, "dropped": 1}


def test_line_numbers_are_absent_on_the_side_a_line_does_not_exist():
    rows = markdown.diff_lines("keep\n", "keep\nadded\n")
    added = [row for row in rows if row["kind"] == "add"][0]
    assert added["old_line"] is None
    assert added["new_line"] == 2


def test_a_long_unchanged_run_is_stood_down_to_one_row():
    old = "\n".join(["x"] * 40 + ["old"]) + "\n"
    new = "\n".join(["x"] * 40 + ["new"]) + "\n"
    rows = markdown.diff_lines(old, new, context=3)
    skips = [row for row in rows if row["kind"] == "skip"]
    assert len(skips) == 1
    # 40 unchanged lines, three kept at each end of the run.
    assert skips[0]["hidden"] == 40 - 6
    assert skips[0]["old_line"] is None and skips[0]["new_line"] is None


def test_a_short_unchanged_run_is_cheaper_to_show_than_to_summarise():
    old = "a\nb\nc\nOLD\n"
    new = "a\nb\nc\nNEW\n"
    rows = markdown.diff_lines(old, new, context=3)
    assert not any(row["kind"] == "skip" for row in rows)


def test_inserting_at_the_top_does_not_report_the_whole_file_as_changed():
    # The reason this is line-based and not block-based: a block is addressed by
    # its index, and everything below an insert would shift.
    body = "\n".join(f"line {n}" for n in range(30))
    rows = markdown.diff_lines(body + "\n", "# New heading\n" + body + "\n")
    assert markdown.diff_tally(rows) == {"added": 1, "dropped": 0}


def test_a_file_emptied_reports_every_line_dropped():
    rows = markdown.diff_lines("one\ntwo\nthree\n", "")
    assert markdown.diff_tally(rows) == {"added": 0, "dropped": 3}


# --- labels -------------------------------------------------------------------------

ASKED = """# Plan 3

Some words.

## 1. Aim

What is it for?

**Aim:**

**Why now:** because
it is due

**Proof:**

- one
- two

## 2. Close

**Before**

- **Asked:**
- **Total:** 5

| A | B |
|---|---|
| x | y |

Said after.
"""


def labels(text):
    return {(group["heading"], item["label"]): item["value"] for group in label_groups(split_blocks(text))
            for item in group["items"] if item["kind"] == "label"}


def test_labels_are_read_with_their_answers_beside_and_under_them():
    assert labels(ASKED) == {
        ("1. Aim", "Aim"): "", ("1. Aim", "Why now"): "because\nit is due", ("1. Aim", "Proof"): "- one\n- two",
        ("2. Close", "Asked"): "", ("2. Close", "Total"): "5"}
    close = label_groups(split_blocks(ASKED))[-1]
    assert [item["kind"] for item in close["items"]] == ["title", "label", "label", "table"]


@pytest.mark.parametrize("heading, label", [
    ("1. Aim", "Aim"), ("1. Aim", "Why now"), ("1. Aim", "Proof"), ("2. Close", "Asked"), ("2. Close", "Total")])
@pytest.mark.parametrize("answer", [
    "", "Plain", "Two\nlines", "- a\n- b", "Para one\n\nPara two", "# Not a heading", "| not | a table |\n|---|---|",
    "**Aim:** trick", "a **bold** word", "<!-- not hidden", "1. first\n2. second", "```\ncode", "a | b"])
def test_an_answer_reads_back_as_typed_and_changes_nothing_else(heading, label, answer):
    was = labels(ASKED)
    written = answer_label(ASKED, heading, label, 0, was[(heading, label)], answer)
    now = labels(written)
    flat = lambda text: [line.strip() for line in text.split("\n") if line.strip()]
    assert flat(now.pop((heading, label))) == flat(answer)
    was.pop((heading, label))
    assert now == was
    assert "\n\nSaid after.\n" in written and "Some words." in written and "| x | y |" in written
    # Answered back to what it was, the file says what it said.
    assert labels(answer_label(written, heading, label, 0, labels(written)[(heading, label)],
                               labels(ASKED)[(heading, label)])) == labels(ASKED)


def test_an_answer_is_refused_when_the_label_moved_on():
    with pytest.raises(SpliceRefused):
        answer_label(ASKED, "2. Close", "Total", 0, "4", "6")
    with pytest.raises(SpliceRefused):
        answer_label(ASKED, "2. Close", "Gone", 0, "", "6")


def test_a_document_that_never_asked_gains_the_label_under_its_first_heading():
    assert add_label("# Plan 3\n\nWords.\n", "Aim", "Ship\nit") == "# Plan 3\n\n**Aim:** Ship<br>it\n\nWords.\n"
    assert labels(add_label("", "Aim", "Ship")) == {("", "Aim"): "Ship"}
