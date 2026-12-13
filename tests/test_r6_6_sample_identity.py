"""R6.6: a sample age identity (Victor asked for a key to try). `samples/10-packages/keyed.mdq.age` is the report
encrypted to the published sample identity in `sample-identity.txt`; pasting that file unlocks it."""
import shutil

from mdq_reader.host.packages import parse_identities
from r5_helpers import SAMPLES, client

SAMPLE = SAMPLES / "10-packages"


def test_the_sample_identity_file_is_valid():
    text = (SAMPLE / "sample-identity.txt").read_text()
    assert "SAMPLE" in text.splitlines()[0]  # says it is published on purpose
    assert len(parse_identities(text)) == 1


def test_pasting_the_identity_file_unlocks_the_keyed_sample(tmp_path):
    root = tmp_path / "s"
    shutil.copytree(SAMPLE, root)
    c = client(root, None)
    assert c.post("/api/render", json={"path": "keyed.mdq.age"}).json()["needs_key"] is True
    wrong = c.post("/api/unlock", json={"path": "keyed.mdq.age", "passphrase": "harbour cafe"}).json()
    assert wrong["unlocked"] is False  # encrypted to the identity, not with a passphrase
    a = c.post("/api/unlock", json={"path": "keyed.mdq.age",
                                    "identity": (SAMPLE / "sample-identity.txt").read_text()}).json()
    assert a["unlocked"] is True, a
    r = c.post("/api/render", json={"path": "keyed.mdq.age"}).json()
    assert r["path"] == "keyed.mdq.age/document.md" and "Harbour cafe, first quarter" in r["html"]
    assert r["package"]["key"] == "identity"
