# Packages

A `.mdq` package is one ZIP file holding a whole document: its manifest, Markdown files, data and images.

- [Harbour cafe report](report.mdq): a package. Its links, image and calc work inside it.
- [A section inside it](report.mdq/sections/costs.md): a package member, opened directly.
- [Pay review](secret.mdq.age): an encrypted package (`age`). The reader asks for its key; this sample's passphrase
  is `harbour cafe`.
- [Keyed report](keyed.mdq.age): the report encrypted to an age identity instead. Paste the contents of
  `sample-identity.txt` (in this folder) into the identity box. That key is published on purpose: a sample only.

Their sources are in `.src/` (hidden from the files list); `uv run python scripts/build_sample_packages.py`
builds `report.mdq` from them, byte for byte the same every time, and encrypts `secret.mdq.age` and `keyed.mdq.age`.
