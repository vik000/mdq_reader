"""R6.3: the manifest view. A document in a package comes with a Package section: the manifest (format, version,
entrypoint, features, encryption, network requests) and the members, each opened, shown as text, or just listed."""
import shutil

import pytest

from mdq_reader.host.packages import MemberInfo, PackageStore, package_view
from r5_helpers import SAMPLES, client, serve5  # noqa: F401
from r6_helpers import MANIFEST, REPORT, package, report


@pytest.fixture
def root(tmp_path):
    (tmp_path / "report.mdq").write_bytes(report())
    (tmp_path / "plain.md").write_text("# Plain\n")
    (tmp_path / "broken.mdq").write_bytes(b"PK\x03\x04 nope")
    return tmp_path


def test_view_of_an_open_package(root):
    v = package_view(PackageStore(root), "report.mdq/sections/costs.md")
    assert v.path == "report.mdq" and v.member == "sections/costs.md" and v.state == "open"
    assert v.encrypted is False and v.problem is None
    assert v.manifest == {"format": "mdq", "version": "0.1", "entrypoint": "document.md",
                          "features": ["core", "package"]}
    assert v.files == (
        MemberInfo("manifest.yaml", "text", len(REPORT["manifest.yaml"].encode())),
        MemberInfo("document.md", "document", len(REPORT["document.md"].encode())),
        MemberInfo("sections/costs.md", "document", len(REPORT["sections/costs.md"].encode())),
        MemberInfo("sections/team.md", "document", len(REPORT["sections/team.md"].encode())),
        MemberInfo("assets/chart.png", "image", len(REPORT["assets/chart.png"])),
    )


def test_the_package_itself_shows_its_entrypoint(root):
    assert package_view(PackageStore(root), "report.mdq").member == "document.md"


def test_not_in_a_package(root):
    assert package_view(PackageStore(root), "plain.md") is None


def test_a_broken_package(root):
    v = package_view(PackageStore(root), "broken.mdq")
    assert v.state == "broken" and v.manifest is None and v.files == ()
    assert v.problem.startswith("package broken.mdq: not a zip archive")


def test_a_locked_package(tmp_path):
    pyrage = pytest.importorskip("pyrage")
    (tmp_path / "s.mdq.age").write_bytes(pyrage.passphrase.encrypt(report(), "pw"))
    v = package_view(PackageStore(tmp_path), "s.mdq.age")
    assert v.state == "locked" and v.encrypted is True and v.files == () and v.manifest is None


def test_requests_are_shown_as_requests(tmp_path):
    m = MANIFEST + "requirements:\n  network: required\n  hosts: [api.example.org]\n"
    (tmp_path / "n.mdq").write_bytes(package({"document.md": "# N\n"}, manifest=m))
    v = package_view(PackageStore(tmp_path), "n.mdq")
    assert v.requests["requirements"] == {"network": "required", "hosts": ["api.example.org"]}


def test_render_answers_with_the_package(root):
    c = client(root, None)
    r = c.post("/api/render", json={"path": "report.mdq"}).json()
    assert r["package"]["path"] == "report.mdq" and r["package"]["member"] == "document.md"
    assert r["package"]["files"][0] == {"name": "manifest.yaml", "kind": "text", "size": len(REPORT["manifest.yaml"])}
    assert c.post("/api/render", json={"path": "plain.md"}).json()["package"] is None
    broken = c.post("/api/render", json={"path": "broken.mdq"}).json()
    assert broken["package"]["state"] == "broken" and broken["html"] == ""


# --- the page ----------------------------------------------------------------------------------------------------

playwright_api = pytest.importorskip("playwright.sync_api")
expect = playwright_api.expect


@pytest.mark.browser
def test_package_section(serve5, open_page, tmp_path):  # noqa: F811
    root = tmp_path / "s"
    shutil.copytree(SAMPLES / "10-packages", root)
    w = open_page(serve5(root, "report.mdq"))
    p = w.page
    expect(p.locator("#mdqr-path")).to_have_text("report.mdq/document.md")
    section = p.locator(".mdqr-data-section", has=p.get_by_role("heading", name="Package"))
    expect(section.locator(".mdqr-manifest")).to_contain_text("entrypoint")
    expect(section.locator(".mdqr-manifest")).to_contain_text("core, package")
    expect(section).to_contain_text("6 files: see the files list.")  # R6.6: the files moved to the files list
    pkg = p.locator(".tree > li.package", has_text="report.mdq")
    expect(pkg.locator("> .file")).to_have_attribute("aria-current", "page")
    expect(p.locator(".tree .package > .file", has_text="report.mdq")).to_have_attribute("aria-current", "page")
    expect(p.locator("#mdqr-document img")).to_have_js_property("naturalWidth", 320)  # the SVG, from the package
    # a member document opens in the reader; the package stays marked in the files list
    pkg.locator(".members").get_by_role("button", name="sections/team.md").click()
    expect(p.locator("#mdqr-path")).to_have_text("report.mdq/sections/team.md")
    expect(p.locator("#mdqr-document h2")).to_have_text("Who was on shift")
    expect(pkg.locator("> .file")).to_have_attribute("aria-current", "page")
    # a text member opens in the source view
    pkg.locator(".members").get_by_role("button", name="data/months.yaml").click()
    expect(p.locator("#mdqr-source-text")).to_contain_text("january: 38900")
    p.keyboard.press("Escape")
    # links between members
    pkg.locator(".members").get_by_role("button", name="document.md", exact=True).click()
    p.locator("#mdqr-document a", has_text="Costs").click()
    expect(p.locator("#mdqr-path")).to_have_text("report.mdq/sections/costs.md")
    assert w.errors == [] and w.foreign == [] and w.dialogs == []
