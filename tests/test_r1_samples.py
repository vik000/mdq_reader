"""The sample documents in samples/ keep compiling and keep showing what they claim to show."""
import json
from decimal import Decimal
from pathlib import Path

import mdq
import pytest

SAMPLES = Path(__file__).parents[1] / "samples"


def build(sample: str, entry: str, **kw) -> str:
    return mdq.compile(entry, mdq.DirectoryFS(SAMPLES / sample), **kw).markdown


def test_trip_budget():
    md = build("01-trip-budget", "trip.mdq", profile="gfm")
    assert "| **Total** | **3960 EUR** |" in md
    assert "660 EUR per person" in md
    assert "10.460736 km" in md and "220 degC" in md
    assert "- [ ] Visit Sintra" in md
    assert "For finance" not in md
    assert "## For finance" in build("01-trip-budget", "trip.mdq", inputs={"audience": "finance"})


def test_team_handbook():
    md = build("02-team-handbook", "handbook/handbook.mdq")
    assert "Northwind Labs, edition 3 (draft)" in md  # project + folder .mdq.yaml + sidecar
    assert "Team lead: Ada, 7 people" in md  # data file
    assert "- [First week](#first-week)" in md  # toc
    assert "![Team photo](chapters/images/team.svg)" in md  # rebased image
    assert '<a id="golden-rule"></a>Never deploy' in md  # block import keeps its anchor
    assert "Pair with Grace" in md  # variables visible inside an imported file
    assert "frontmatter of an imported file" not in md
    assert "[Terms](glossary.md#terms)" in md


def test_field_notes_profiles():
    cm = build("03-field-notes", "notes.mdq")
    gfm = build("03-field-notes", "notes.mdq", profile="gfm")
    assert "> **Note**" in cm and "> **Warning**" in cm
    assert "`E = mc^2`" in cm and "$E = mc^2$" in gfm
    assert "(Hopper 1952)" in cm and "## References" in cm
    assert "## Raw measurements" in cm
    assert "[^einstein]: Einstein, 1905." in cm


def snapshot():
    return json.loads((SAMPLES / "04-portfolio" / "snapshot.json").read_text(), parse_float=Decimal)


def test_portfolio_with_snapshot():
    md = build("04-portfolio", "portfolio.mdq", inputs={"quarter": "Q4"}, snapshot=snapshot())
    assert "Portfolio check, Q4" in md
    assert "a gain of 5670 USD" in md


def test_portfolio_without_snapshot_is_unresolved():
    with pytest.raises(mdq.MdqError) as e:
        build("04-portfolio", "portfolio.mdq", inputs={"quarter": "Q4"})
    assert e.value.code == "MDQ_SOURCE_UNRESOLVED"


def test_portfolio_declares_one_http_source():
    decls = {d.name: d for d in mdq.validate_sources("portfolio.mdq", mdq.DirectoryFS(SAMPLES / "04-portfolio"))}
    assert decls["price"].url == "https://quotes.example.invalid/v1/ACME"
    assert decls["quarter"].source is None
