"""R12.8 robustness (Victor: "I expect the versioning system to be particularly robust"):
- random edit histories: every version, at any time, comes back byte for byte;
- a crash at EVERY write step of a save: the file is the old or the new bytes, never anything else; the history
  still loads; every version it lists still reads back exactly; the next save works.
"""
from __future__ import annotations

import os
import random
from pathlib import Path

import pytest

from mdq_reader.host import versions as versions_module
from mdq_reader.host.versions import ORIGINAL, VersionStore, sha256

WORDS = ["alpha", "beta", "gamma", "délta", "ε", "🙂", "", "  indented", "- [ ] task", "| a | b |", "\t"]


def mutate(rng: random.Random, data: bytes) -> bytes:
    lines = data.decode().splitlines(keepends=True)
    for _ in range(rng.randint(1, 4)):
        what = rng.choice(["add", "delete", "change", "move", "endings"])
        line = " ".join(rng.choice(WORDS) for _ in range(rng.randint(0, 6))) + rng.choice(["\n", "\r\n", "\n"])
        if what == "add" or not lines:
            lines.insert(rng.randint(0, len(lines)), line)
        elif what == "delete":
            del lines[rng.randrange(len(lines))]
        elif what == "change":
            lines[rng.randrange(len(lines))] = line
        elif what == "move":
            lines.insert(rng.randint(0, len(lines) - 1), lines.pop(rng.randrange(len(lines))))
        else:
            i = rng.randrange(len(lines))
            lines[i] = lines[i].rstrip("\r\n") + rng.choice(["", "\n", "\r\n"])
    return "".join(lines).encode()


@pytest.mark.parametrize("seed", range(25))
def test_random_histories_read_back_exactly(tmp_path, seed):
    rng = random.Random(seed)
    first = "".join(f"line {i} {rng.choice(WORDS)}\n" for i in range(rng.randint(0, 80))).encode()
    (tmp_path / "doc.md").write_bytes(first)
    store = VersionStore(tmp_path, lambda: "2026-12-15T22:00:00Z")
    expected = {ORIGINAL: first}
    data = first
    for step in range(rng.randint(30, 60)):
        if rng.random() < 0.15 and len(expected) > 1:
            vid = rng.choice(sorted(expected))
            v = store.restore("doc.md", vid, base=sha256(data))
            data = expected[vid]
        else:
            data = mutate(rng, data)
            if rng.random() < 0.1:  # another program changes the file between saves: kept as its own version
                previous = (tmp_path / "doc.md").read_bytes()
                (tmp_path / "doc.md").write_bytes(data)
                outside = data
                data = mutate(rng, data)
                v = store.save("doc.md", data, base=None)
                if outside != previous:  # a change that changed nothing is not a change
                    kept = store.history("doc.md").versions[-2]
                    # kept as "changed outside the reader", or as the original if nothing was saved before
                    assert kept.note in ("changed outside the reader", "before the first change")
                    expected[kept.id] = outside
            else:
                v = store.save("doc.md", data, base=None)
        expected[v.id] = data
        assert (tmp_path / "doc.md").read_bytes() == data
        if step % 7 == 0:  # check the whole history now and then, not only at the end
            for vid, want in expected.items():
                assert store.read("doc.md", vid) == want, (seed, step, vid)
    history = store.history("doc.md")
    assert history.problem is None and not history.changed_outside
    for v in history.versions:
        got = store.read("doc.md", v.id)
        assert sha256(got) == v.sha256 and len(got) == v.size
        assert got == expected[v.id]


def replace_calls(tmp_path: Path, save) -> int:
    """How many renames one save makes (each is a place a crash can happen)."""
    count = 0
    real = os.replace

    def counting(src, dst, *a, **k):
        nonlocal count
        count += 1
        return real(src, dst, *a, **k)

    versions_module.os.replace = counting
    try:
        save()
    finally:
        versions_module.os.replace = real
    return count


@pytest.mark.parametrize("history_length", [0, 1, 2, 19, 20, 21])
def test_a_crash_at_every_step_loses_nothing(tmp_path, history_length):
    def fresh(root: Path) -> VersionStore:
        (root / "doc.md").write_bytes(b"# v0\n" + b"same line\n" * 50)
        s = VersionStore(root, lambda: "2026-12-15T22:00:00Z")
        for i in range(1, history_length + 1):
            s.save("doc.md", f"# v{i}\n".encode() + b"same line\n" * 50, base=None)
        return s

    new = b"# the new one\n" + b"same line\n" * 50
    probe = tmp_path / "probe"
    probe.mkdir()
    probe_store = fresh(probe)
    steps = replace_calls(probe, lambda: probe_store.save("doc.md", new, base=None))
    assert steps >= 2
    for crash_at in range(1, steps + 1):
        root = tmp_path / f"crash{crash_at}"
        root.mkdir()
        store = fresh(root)
        before = (root / "doc.md").read_bytes()
        listed_before = {v.id: store.read("doc.md", v.id) for v in store.history("doc.md").versions}
        real = os.replace
        n = 0

        def crash(src, dst, *a, crash_at=crash_at, real=real, **k):
            nonlocal n
            n += 1
            if n == crash_at:
                raise KeyboardInterrupt("killed")
            return real(src, dst, *a, **k)

        versions_module.os.replace = crash
        try:
            with pytest.raises(KeyboardInterrupt):
                store.save("doc.md", new, base=None)
        finally:
            versions_module.os.replace = real
        now = (root / "doc.md").read_bytes()
        assert now in (before, new), crash_at
        history = store.history("doc.md")
        assert history.problem is None, (crash_at, history.problem)
        for v in history.versions:  # everything listed still reads back exactly
            got = store.read("doc.md", v.id)
            assert sha256(got) == v.sha256
            if v.id in listed_before:
                assert got == listed_before[v.id]
        # nothing that was listed before is lost
        assert set(listed_before) <= {v.id for v in history.versions}
        # and the next save works, keeping a file changed by the crash as its own version
        store.save("doc.md", b"after the crash\n", base=sha256(now))
        final = store.history("doc.md")
        assert final.problem is None and store.read("doc.md", final.versions[-1].id) == b"after the crash\n"
        if now == new:
            assert any(store.read("doc.md", v.id) == new for v in final.versions)
