# The one place for the name

Everything that a person sees takes the name of this marketplace from **`name.json`**, and its sign from **`sign.svg`** (D-196).

| In `name.json` | What it is |
| --- | --- |
| `latin` | The name in Latin letters. One word or two: 2 to 14 signs in all |
| `amharic` | The name in Amharic letters, as it is spoken |
| `file` | Small letters without a space, for the names of files that people download |
| `short` | Two capital letters: every new order gets a number that begins with them |
| `article` | "a" or "an", as one says it before the name in English |
| `common` | Which of the two is an ordinary word of the texts too; `make.py` finds it out. The checks leave it out, because nobody can tell the word from the name |
| `first` | The very first name. It never changes: what people did with a text (read it, corrected it) is kept by it |
| `earlier` | The names before this one, also a spelling or two letters that were corrected. Their order numbers go on working, and no shop may take them |

**To give it another name,** from `apps/api`:

```bash
uv run python ../../brand/make.py name --latin "Two Words" --amharic "ሁለት ቃላት" --short TW
```

That writes `name.json`, moves the old name to `earlier`, and makes everything that follows from it. After a change by hand, or of the sign, `make.py` alone does the second half, and
`make.py --check` says what is out of date. The whole day, with what the founder does by hand: `docs/runbooks/the-new-name.md`.

**In a text** the name is never written out. A check fails when it is.

| Write | Read |
| --- | --- |
| `[[brand]]` | the name in Latin letters |
| `[[a brand]]`, `[[A brand]]` | with "a" or "an" before it |
| `[[brand:am]]` | the name in Amharic letters. What is joined to it is written right before or behind: `የ[[brand:am]]`, `[[brand:am]]ን` |

These stand in the messages of the web app, in the texts of the API and in the first drafts of the rules, and are filled in when a program starts. In code: `markx/core/brand.py` and
`apps/web/src/lib/brand.ts`.

What only engineers see keeps its first name: the packages, the settings (`MARKX_…`), the containers, the stores and this repository.
