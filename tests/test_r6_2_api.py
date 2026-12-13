"""R6.2: packages in the API and the page. A package is listed in the files, opens its entrypoint, and its links,
images, data files and source view work inside it; problems point into it; Sources, approval and Refresh work for a
document in a package as for one in a folder. `samples/10-packages` is built from its sources byte for byte."""
import shutil
import subprocess
import sys
from decimal import Decimal
from pathlib import Path

import pytest

from mdq_reader.check import check_project
from mdq_reader.cli import main
from mdq_reader.host.policy import Settings, UserPolicy
from mdq_reader.host.snapshots import load_snapshot
from r5_helpers import NOW, FakeTransport, client
from r6_helpers import MANIFEST, package, report

REPO = Path(__file__).parents[1]
SAMPLE = REPO / "samples" / "10-packages"


@pytest.fixture
def root(tmp_path):
    (tmp_path / "report.mdq").write_bytes(report())
    (tmp_path / "notes.mdq").write_text("# Notes\n\n[The report](report.mdq) and [its team](report.mdq/sections/team.md)\n")
    (tmp_path / "broken.mdq").write_bytes(b"PK\x03\x04 not really")
    return tmp_path


def render(c, path, **body):
    return c.post("/api/render", json={"path": path, **body}).json()


def test_tree_lists_packages(root):
    (root / "secret.mdq.age").write_bytes(b"age-encryption.org/v1\n")
    entries = client(root, None).get("/api/tree").json()["entries"]
    assert {e["path"]: e["kind"] for e in entries} == {
        "broken.mdq": "package", "notes.mdq": "doc", "report.mdq": "package", "secret.mdq.age": "package"}


def test_a_package_opens_its_entrypoint(root):
    r = render(client(root, None), "report.mdq")
    assert r["path"] == "report.mdq/document.md"
    assert r["diagnostics"] == []
    assert "<h1" in r["html"] and "Quarterly report" in r["html"]
    # links between members open in the reader, the image comes from the package
    assert 'href="/view/report.mdq/sections/costs.md#costs"' in r["html"]
    assert 'href="/view/report.mdq/sections/team.md"' in r["html"]
    assert 'src="/doc/report.mdq/assets/chart.png"' in r["html"]


@pytest.mark.parametrize("path", ["report.mdq/", "report.mdq/document.md"])
def test_other_ways_to_the_entrypoint(root, path):
    r = render(client(root, None), path)
    assert r["path"] == "report.mdq/document.md" and r["diagnostics"] == []


def test_the_launch_document_can_be_a_package(root):
    r = client(root, "report.mdq").post("/api/render", json={}).json()
    assert r["path"] == "report.mdq/document.md"


def test_a_member_links_back(root):
    r = render(client(root, None), "report.mdq/sections/costs.md")
    assert r["path"] == "report.mdq/sections/costs.md"
    assert 'href="/view/report.mdq/document.md"' in r["html"]
    assert r["diagnostics"] == []


def test_links_into_a_package_from_the_folder(root):
    r = render(client(root, None), "notes.mdq")
    assert 'href="/view/report.mdq"' in r["html"]
    assert 'href="/view/report.mdq/sections/team.md"' in r["html"]
    assert r["diagnostics"] == []  # both targets exist: no broken-link warning


def test_broken_links_inside_a_package_are_warnings(tmp_path):
    (tmp_path / "p.mdq").write_bytes(package({
        "document.md": "# P\n\n[gone](nothing.md) [no anchor](other.md#nowhere) ![x](missing.png) [ok](other.md)\n",
        "other.md": "# Other\n"}))
    r = render(client(tmp_path, None), "p.mdq")
    assert sorted((d["code"], d["message"]) for d in r["diagnostics"]) == [
        ("MDQ_READER_BROKEN_IMAGE", 'image "missing.png": p.mdq/missing.png does not exist'),
        ("MDQ_READER_BROKEN_LINK", 'link "nothing.md": p.mdq/nothing.md does not exist'),
        ("MDQ_READER_BROKEN_LINK", 'link "other.md#nowhere": no heading or anchor "nowhere" in p.mdq/other.md'),
    ]


def test_a_hostile_package_is_a_diagnostic(root):
    r = render(client(root, None), "broken.mdq")
    assert r["path"] == "broken.mdq" and r["html"] == ""
    (d,) = r["diagnostics"]
    assert d["code"] == "MDQ_INVALID_SYNTAX" and d["path"] == "broken.mdq"


def test_images_are_served_from_the_package(root):
    c = client(root, None)
    r = c.get("/doc/report.mdq/assets/chart.png")
    assert r.status_code == 200
    assert r.headers["content-type"] == "image/png"
    assert r.content.startswith(b"\x89PNG")
    assert "sandbox" in r.headers["content-security-policy"]
    for missing in ("/doc/report.mdq/assets/none.png", "/doc/report.mdq/document.md", "/doc/report.mdq/manifest.yaml",
                    "/doc/broken.mdq/x.png", "/doc/report.mdq"):
        assert c.get(missing).status_code == 404, missing


def test_source_view_of_members(root):
    c = client(root, None)
    r = c.post("/api/source", json={"path": "report.mdq/manifest.yaml"}).json()
    assert r["text"].startswith("format: mdq") and r["path"] == "report.mdq/manifest.yaml"
    r = c.post("/api/source", json={"path": "report.mdq/sections/costs.md"}).json()
    assert r["text"] == "# Costs\n\n[Back](../document.md)\n"


@pytest.mark.parametrize("path,code", [
    ("report.mdq", "MDQ_READER_NOT_TEXT"),  # the archive itself
    ("report.mdq/assets/chart.png", "MDQ_READER_NOT_TEXT"),
    ("report.mdq/nothing.md", "MDQ_READER_NOT_FOUND"),
    ("broken.mdq/document.md", "MDQ_INVALID_SYNTAX"),
    ("x.mdq.age", "MDQ_READER_NOT_TEXT"),
])
def test_source_view_refusals(root, path, code):
    r = client(root, None).post("/api/source", json={"path": path}).json()
    assert r["text"] is None and r["diagnostics"][0]["code"] == code


def test_problem_locations_open_in_the_source_view(tmp_path):
    (tmp_path / "p.mdq").write_bytes(package({"document.md": "# P\n\n![[part.md]]\n", "part.md": "\n{{nope}}\n"}))
    c = client(tmp_path, None)
    (d,) = render(c, "p.mdq")["diagnostics"]
    assert (d["path"], d["line"]) == ("p.mdq/part.md", 2)
    assert c.post("/api/source", json={"path": d["path"]}).json()["text"] == "\n{{nope}}\n"


# --- sources in a package (R5 features) ---------------------------------------------------------------------------

PRICE = "https://api.example.org/price"
SOURCED = MANIFEST + (f"variables:\n  price:\n    type: number\n    unit: USD\n    source:\n      kind: http\n"
                      f"      url: {PRICE}\n      format: text\nrequirements:\n  network: optional\n"
                      f"  hosts: [api.example.org]\n")


def test_sources_approval_and_refresh_in_a_package(tmp_path):
    root = tmp_path / "p"
    root.mkdir()
    (root / "q.mdq").write_bytes(package({"document.md": "Price {{price}}\n"}, manifest=SOURCED))
    user = UserPolicy(tmp_path / "user")
    user.save(Settings("on"))
    t = FakeTransport({PRICE: b"187.25\n"})
    c = client(root, None, user, clock=lambda: NOW, transport=t)
    before = render(c, "q.mdq")
    assert before["needs_refresh"] == ["price"] and t.calls == []
    assert before["permission"]["state"] == "needs_approval"
    assert before["permission"]["requested"]["files"][0]["file"] == "q.mdq/manifest.yaml"
    assert c.post("/api/permission", json={"path": "q.mdq", "allow": True}).json()["changed"]
    a = c.post("/api/refresh", json={"path": "q.mdq"}).json()
    assert a["refreshed"] is True, a
    assert a["snapshot"] == ".mdq-reader/snapshots/q.mdq/document.md.json"
    assert load_snapshot(root, "q.mdq/document.md").entries[0]["value"] == Decimal("187.25")
    after = render(c, "q.mdq")
    assert "Price 187.25 USD" in after["html"]
    assert after["sources"]["declared"][0]["fetched_here"] is True
    # the approval is stored under the member's real path, inside the package file
    assert list(user.grants()) == [str((root / "q.mdq").resolve() / "document.md")]


def test_permission_for_a_missing_member_is_404(root):
    c = client(root, None)
    assert c.post("/api/permission", json={"path": "report.mdq/nothing.md", "allow": True}).status_code == 404
    assert c.post("/api/refresh", json={"path": "report.mdq/nothing.md"}).status_code == 404


# --- dev tool and checker -------------------------------------------------------------------------------------------


def test_check_follows_links_into_packages(root):
    results = check_project(root, "notes.mdq")
    assert set(results) == {"notes.mdq", "report.mdq/document.md", "report.mdq/sections/team.md",
                            "report.mdq/sections/costs.md"}
    assert all(not d for d in results.values())


def test_cli_render_a_package(root, capsys):
    assert main(["render", str(root / "report.mdq")]) == 0
    assert "Quarterly report" in capsys.readouterr().out


def test_cli_check_the_sample(capsys):
    assert main(["check", str(SAMPLE)]) == 0


# --- samples/10-packages -------------------------------------------------------------------------------------------


def test_sample_package_is_its_build():
    r = subprocess.run([sys.executable, str(REPO / "scripts" / "build_sample_packages.py"), "--check"],
                       check=False, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr


def test_sample_opens(tmp_path):
    root = tmp_path / "s"
    shutil.copytree(SAMPLE, root)
    c = client(root, "index.md")
    r = render(c, "report.mdq")
    assert r["path"] == "report.mdq/document.md" and r["diagnostics"] == []
    assert "Harbour cafe, first quarter" in r["html"] and "Ana Lima" in r["html"]
    assert 'src="/doc/report.mdq/assets/takings.svg"' in r["html"]
    assert 'href="/source/report.mdq/data/months.yaml"' in r["html"]
    revenue = next(v for b in r["data"]["calc"] for v in b["results"] if v["name"] == "revenue")
    assert revenue["value"] == "125580" and revenue["currency"] == "EUR"
    assert c.get("/doc/report.mdq/assets/takings.svg").headers["content-type"] == "image/svg+xml"
