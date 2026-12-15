"""R12.6 gate fix: the Settings form is locked while the saved settings load. Before, a choice made in that moment
(network On) was overwritten by the loaded values, and Save then sent the old ones (R5.3 and R5.6 failed now and
then once R12.3 made the page do one more request)."""
from pathlib import Path

STATIC = Path(__file__).resolve().parents[1] / "src" / "mdq_reader" / "static"


def test_the_form_is_disabled_until_the_settings_are_in():
    js = (STATIC / "settings.js").read_text()
    show = js[js.index("export async function showSettings"):]
    show = show[: show.index("\n}\n")]
    assert show.index("setBusy(true)") < show.index("await settings()") < show.index("fill(answer)")
    assert "finally" in show and "setBusy(false)" in show
    assert "element.disabled = busy" in js
