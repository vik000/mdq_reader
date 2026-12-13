# Package shelf

Five more packages, each one **a single page** in one file. Open this folder with **Open Folder…**, then click
through. Each package exercises something different.

| Package | Open it to test |
|---|---|
| [Smoky bean stew](recipe.mdq) | a required input (`servings`), calc with grams and millilitres, an image, a section imported from another file inside the package |
| [A walk along the cliffs](field-guide.mdq) | rich content inside a package: callouts, maths, two Mermaid diagrams, details, columns, footnotes |
| [Website quote](quote.mdq) | two inputs (`client`, `discount`), money with VAT, a conversion to US dollars with this folder's exchange rates |
| [Lighthouse diary](diary.mdq.age) | an encrypted package, passphrase `lighthouse keeper` (maths and an image once unlocked) |
| [Household ledger](ledger.mdq.age) | encrypted to an age identity: paste the contents of `sample-identity.txt` (in this folder) |

Members can be opened directly too: [the stew's notes](recipe.mdq/parts/notes.md) (it asks for `servings` too: inputs belong to the whole package), or a heading inside a
member: [how to store it](recipe.mdq/parts/notes.md#storage).

The packages are built from `.src/` (hidden from the files list) by `uv run python scripts/build_sample_packages.py`.
The keys are published on purpose: never protect anything real with them.
