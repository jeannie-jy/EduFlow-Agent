# OpenDSA dependencies — development regression only

These roots have already been used in development. This package is not unseen
holdout material and cannot establish independent quality improvement.

The 13 source files are pinned to OpenDSA commit
`feb6de5daf2bce46cab38ab84877eff97f8ad3a1`. The three RST roots and MIT license
match the previously frozen raw bytes. Original paths, URLs, byte counts and
SHA256 hashes are in `sources/package.json`; the license notice is retained.

Approved manifest SHA256:
`cde59a51cf75307d3e69af28da5afea2b3aa36ba7b95d3dbb8b896cd505c0dbc`.

The offline extractor reads only declared code tags and constant JavaScript
message calls / referenced English JSON strings. It does not execute scripts,
compute dynamic messages, resolve arbitrary uploaded paths or fetch assets.
Partial and missing dependencies remain explicit. Root text and original
dependency text retain exact character ranges in separate sections.

From the `agent` directory, with optional `requirements-source-packages.txt`:

```powershell
.venv/Scripts/python.exe -m scripts.extract_source_package --package-dir evals/datasets/opendsa_dependencies_20261013/sources --approved-manifest-sha256 cde59a51cf75307d3e69af28da5afea2b3aa36ba7b95d3dbb8b896cd505c0dbc --output-dir ../tmp/new-source-package-output
```

The original preparation attempt remains in
`tmp/opendsa-dependencies-20261013-1`: its DijkstraPQ binding tag was incorrect
and was corrected after inspecting the actual RST/code, without overwriting
that snapshot. `sources/package.json` is the corrected preparation snapshot.

Current extraction recovers 6 tagged code blocks and 17 static narration
blocks; 10 dynamic narration calls are deliberately not evaluated. This is
parsing evidence, not semantic support, recall or task-delivery acceptance.
