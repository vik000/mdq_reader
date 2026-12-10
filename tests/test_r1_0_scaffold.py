"""R1.0: the project installs, and mdq provides what R1 needs."""
import importlib

import pytest


def test_reader_package_imports():
    import mdq_reader

    assert mdq_reader.__version__ == "0.1.0"


@pytest.mark.parametrize("layer", ["host", "render", "api"])
def test_layers_import(layer):
    importlib.import_module(f"mdq_reader.{layer}")


def test_mdq_is_installed_with_the_public_api_r1_uses():
    import mdq

    for name in ("compile", "DirectoryFS", "MemoryFS", "MdqError", "version_info"):
        assert hasattr(mdq, name), name
    assert mdq.version_info()["package"] == "0.1.0"


def test_mdq_compiles_gfm():
    import mdq

    r = mdq.compile("a.md", {"a.md": "---\ntitle: T\n---\n# {{document.title}}\n\n| a |\n|---|\n| 1 |\n"}, profile="gfm")
    assert "# T" in r.markdown
    assert "| 1 |" in r.markdown


def test_mdq_errors_carry_a_location():
    import mdq

    with pytest.raises(mdq.MdqError) as e:
        mdq.compile("a.md", {"a.md": "# x\n\n{{variables.nope}}\n"})
    assert (e.value.code, e.value.path, e.value.line) == ("MDQ_UNDEFINED_VARIABLE", "a.md", 3)
