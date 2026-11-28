<p align="center">
  <img src="./assets/readme/hero.svg" width="100%" alt="music-tagger turns a messy rekordbox Genre field into genre, subgenre and niche: WOR becomes World, Maghreb &amp; Mashriq, Raï">
</p>

<p align="center">
  <a href="https://github.com/alchimestre/music-tagger/actions/workflows/test.yml"><img src="https://github.com/alchimestre/music-tagger/actions/workflows/test.yml/badge.svg" alt="tests"></a>
  <img src="https://img.shields.io/badge/python-3.11%2B-3776ab" alt="Python 3.11+">
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-green" alt="MIT license"></a>
</p>

An agent skill plus a CLI that rewrite a rekordbox library's flat, half-empty or catch-all genre field as a three-tier typology. Every write is dry-run first, refuses while rekordbox is open, and backs up `master.db` before it touches anything.

## Tiers

| Tier | Lives in | Per track | Examples |
|---|---|---|---|
| 1 · genre | rekordbox `Genre` field | one | `Techno`, `World`, `Folk & Roots` |
| 2 · subgenre | My Tag column `Subgenre` | one | `Raw / Deep / Hypnotic`, `Maghreb & Mashriq` |
| 3 · niche | My Tag column `Niche` | zero or one | `Hypnotic Tool`, `Raï` |

Every level is filterable in the browser, in smart playlists and on CDJ exports.

## Requirements

| Need | Why |
|---|---|
| macOS with rekordbox | `master.db` is SQLCipher-encrypted; the CLI reads it through `pyrekordbox` |
| Python 3.11+ and [uv](https://docs.astral.sh/uv/) | `uv sync` installs the pinned dependencies from `uv.lock` |
| Last.fm API key in `LASTFM_API_KEY` | only for `tags`; a free key, no login; `.env` in the working directory also works |

## Pipeline

```mermaid
flowchart LR
  survey --> dump --> tags --> slices --> classify["classify<br/>(agent)"] --> apply --> verify
  apply -. "--apply<br/>rekordbox quit" .-> backup[(backup_pre_*)]
```

```bash
uv sync
R="uv run python skills/music-tagger/scripts/rbtag.py"
```

| Step | Command | Writes |
|---|---|---|
| Survey the library | `$R survey` | nothing |
| Export tracks | `$R dump --out work/tracks.json` | `work/` |
| Fetch Last.fm tags | `$R tags --tracks work/tracks.json --out work/tracks.tags.json --track-tags` | `work/` |
| Cut classifier slices | `$R slices --taxonomy skills/music-tagger/taxonomy.json --tracks work/tracks.tags.json --outdir work/slices` | `work/` |
| Classify | an agent turns each `work/slices/slice_NN.json` into `work/out/slice_NN.json` ([template](skills/music-tagger/reference/delegation.md)) | `work/` |
| Validate verdicts | `$R apply --taxonomy skills/music-tagger/taxonomy.json --tracks work/tracks.json --verdicts work/out` | nothing |
| Write the typology | the same command plus `--apply` | library |
| Check the result | `$R verify` | nothing |

`--track-tags` adds one request per distinct artist and title: about 2,000 requests, or 9 minutes at 4 per second, for 1,500 tracks. Without it, `tags` fetches artist tags only.

Two repair commands sit outside the pipeline:

| Command | Does |
|---|---|
| `$R rekey [--apply]` | gives UUID-keyed `djmdGenre` / `djmdMyTag` rows the numeric key rekordbox needs to display them |
| `$R smartlist --playlist PsyTrance --genre "Trance & Psy" --not-tag "Hard Trance" [--apply]` | rebuilds a smart playlist's filter and prints how many tracks it matches |

## Safety

1. Quit rekordbox before any `--apply`: the app rewrites `master.db` from memory on exit. Every write path refuses while it runs.
2. Each write first copies the library to `backup_pre_<change>_<timestamp>/master.db` beside it.
3. `apply --apply` commits once: a failure leaves the library untouched, and a success writes a per-track audit CSV next to the backup.
4. Restore by quitting rekordbox and copying the backup's `master.db` over the live one.

## Layout

```text
skills/music-tagger/
  SKILL.md                 the procedure: survey → design → classify → apply → verify
  taxonomy.json            the vocabulary: 15 families, 105 subgenres, 136 niche candidates
  reference/database.md    schema notes, insert templates, write order, state checks
  reference/smartlists.md  smart playlist XML, myTag encoding, escaping, worked example
  reference/delegation.md  slice and verdict schemas, the classifier task template
  scripts/rbtag.py         the CLI
tests/test_rbtag.py        unit tests; no library needed
```

`taxonomy.json` describes one 1,551-track collection of French, Arabic, global electronic and roots music. Adapt it or replace it; `rbtag.py` validates its shape on load.

## Use the skill

Point an agent's skills directory at `skills/music-tagger`:

```bash
ln -s "$PWD/skills/music-tagger" ~/.agents/skills/music-tagger
```

## Test

```bash
uv run python -m unittest discover -s tests
```

## License

MIT, see [LICENSE](LICENSE).
