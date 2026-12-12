"""R2.7 (fix after review): the dev tool's path handling. `serve FOLDER` opens the folder's index document,
whatever the current directory, and a path that does not exist is a usage error instead of a page that shows
only MDQ_MISSING_IMPORT."""
from pathlib import Path

import pytest

from mdq_reader import cli

SAMPLES = Path(__file__).parents[1] / "samples"


@pytest.fixture
def served(monkeypatch):
    seen: dict = {}

    def fake_create_app(root, entry, guard, **options):  # R5.1: serve also passes the user policy
        seen.update(root=root, entry=entry)
        raise SystemExit(0)

    monkeypatch.setattr("mdq_reader.api.app.create_app", fake_create_app)
    return seen


def test_serve_a_folder_by_relative_path_from_the_repository(served, monkeypatch):
    monkeypatch.chdir(SAMPLES.parent)  # exactly what the README tells you to run
    with pytest.raises(SystemExit):
        cli.main(["serve", "samples/06-wiki"])
    assert served == {"root": (SAMPLES / "06-wiki").resolve(), "entry": "index.mdq"}


def test_serve_a_folder_by_relative_path_from_inside_it(served, monkeypatch):
    monkeypatch.chdir(SAMPLES / "06-wiki")
    with pytest.raises(SystemExit):
        cli.main(["serve", "."])
    assert served == {"root": (SAMPLES / "06-wiki").resolve(), "entry": "index.mdq"}


@pytest.mark.parametrize("command", ["serve", "render", "check"])
def test_a_path_that_does_not_exist_is_a_usage_error(command, served, tmp_path, capsys):
    assert cli.main([command, str(tmp_path / "06-wiki")]) == 2
    assert "no such file or folder" in capsys.readouterr().err
    assert served == {}  # no server was started


def test_the_served_folder_renders_its_index(tmp_path):
    from fastapi.testclient import TestClient

    from mdq_reader.api.app import create_app
    from mdq_reader.api.security import TOKEN_HEADER, Guard

    root, entry = cli._locate_folder(SAMPLES / "06-wiki", None)
    client = TestClient(create_app(root, entry, Guard(1, "t")), base_url="http://127.0.0.1:1",
                        headers={TOKEN_HEADER: "t"})
    body = client.post("/api/render", json={}).json()
    assert body["path"] == "index.mdq" and body["diagnostics"] == [] and "Lighthouse wiki" in body["html"]
