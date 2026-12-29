"""Home's grid (docs/specs/home-new-look-F.md §10): home.css's spans and orders, packed the
way `grid-auto-flow: row dense` packs them. Nothing here renders, so a hole would show up
only on a screen of the right width, which is how one reached production."""

import itertools
import pathlib
import re

import pytest

import home_view

CSS = (pathlib.Path(__file__).resolve().parent.parent / "static/css/home.css").read_text()


def rules(width):
    """Every (selector, declarations) of home.css that applies at `width`, in order."""
    css = re.sub(r"/\*.*?\*/", "", CSS, flags=re.S)
    media = re.compile(r"@media \(max-width: ([\d.]+)px\) \{((?:[^{}]*\{[^{}]*\})*)\s*\}")
    blocks = [re.sub(r"@media[^{]*\{(?:[^{}]*\{[^{}]*\})*\s*\}", "", css)]
    blocks += [m[2] for m in media.finditer(css) if width <= float(m[1])]
    for block in blocks:
        for selectors, body in re.findall(r"([^{}]+)\{([^{}]*)\}", block):
            for selector in selectors.split(","):
                yield selector.strip(), body


def pack(width):
    """(columns, rows, {(row, column): card}) with every card present."""
    cards = {name: {"cols": 2, "rows": 1, "order": 0, "shown": True} for name in home_view.ORDER}
    columns = None
    for selector, body in rules(width):
        if selector == ".home-grid" and (m := re.search(r"columns: repeat\((\d+)", body)):
            columns = int(m[1])
        slot = re.fullmatch(r"\.slot-(\w+)", selector)
        if not slot:
            continue
        card = cards[slot[1]]
        if m := re.search(r"grid-column: span (\d)", body):
            card["cols"] = int(m[1])
        if m := re.search(r"grid-row: (?:span (\d)|auto)", body):
            card["rows"] = int(m[1] or 1)
        if m := re.search(r"order: (\d+)", body):
            card["order"] = int(m[1])
        if m := re.search(r"display: (\w+)", body):
            card["shown"] = m[1] != "none"
    taken = {}
    for name in sorted((n for n in cards if cards[n]["shown"]), key=lambda n: cards[n]["order"]):
        card = cards[name]
        for row, col in itertools.product(range(50), range(columns - card["cols"] + 1)):
            cells = [(row + r, col + c) for r in range(card["rows"]) for c in range(card["cols"])]
            if not any(cell in taken for cell in cells):
                taken.update(dict.fromkeys(cells, name))
                break
    return columns, max(row for row, _ in taken) + 1, taken


@pytest.mark.parametrize("width, columns", [(1800, 8), (1500, 6), (1000, 4)])
def test_every_card_present_fills_every_row(width, columns):
    # source: home-new-look-F.md §10 -- "two full rows at 4 across ... which fills three rows"
    got, rows, taken = pack(width)
    assert got == columns
    assert [(r, c) for r in range(rows) for c in range(columns) if (r, c) not in taken] == []


def test_three_across_keeps_the_rank_pair_side_by_side():
    # source: home-new-look-F.md §10 -- at 3 across "7 and 10 move below the rank pair"
    _, rows, taken = pack(1500)
    lines = [[taken[r, c] for c in range(6)] for r in range(rows)]
    pair = lines.index(["artist_ranks"] * 3 + ["song_ranks"] * 3)
    assert lines[pair - 1] == ["grid"] * 2 + ["generation"] * 2 + ["weekly"] * 2
    assert lines[pair + 1] == ["wheel"] * 2 + ["once"] * 2 + ["sessions"] * 2
