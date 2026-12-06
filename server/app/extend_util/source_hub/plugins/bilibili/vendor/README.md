# Bundled BiliNote source

`bilinote/` is the source implementation used by the Source Hub Bilibili channel.
It is bundled here so the desktop application never needs a sibling project checkout
or a separate virtual environment at runtime.

The package only contains code and templates. Credentials, downloaded media,
transcripts, notes, and the material library remain under `data/source_hub/`.
Install its runtime dependencies from `../../../requirements-source-hub.txt` into the
same Python environment as Chaco. ASR engines and models are intentionally optional.
