# Corrections of the Amharic (D-157)

**Tested** in pytest and in a browser journey. **Real world**: not used on a real server yet.

Somebody whose mother tongue is Amharic reads every Amharic text of MarkX, with a link or in the
staff area ("Amharic to read"). The founder takes or leaves each correction there. Taking one
changes nothing on MarkX: this runbook brings the taken ones into the next version.

## 1. Print them, on the server

```bash
cd /opt/markx
sudo infra/production/deploy.sh amharic-corrections > ~/corrections.json
```

It needs no terminal, changes no text, and can be run again at any time. The file lies in the home folder of
whoever runs it, outside the server's copy of the repository. The file holds texts of
MarkX only: the Amharic as it is, the English, the better text, and where it is met. No reader is
named. How many they are is said beside the file. A correction of a text that this version does
not have any more is left out: whoever reads finds the new text unread.

## 2. Put them into the repository

On a branch of its own, from the latest `main`, with `corrections.json` somewhere outside the
repository:

```bash
cd apps/api
uv run python -m scripts.take_amharic --look /path/to/corrections.json
```

```bash
uv run python -m scripts.take_amharic /path/to/corrections.json
```

The first shows what would happen and changes nothing. The second writes each better text wherever
that very text stands: in `apps/web/messages/am.json`, in the modules that write to Telegram, by
email and by SMS, and in the few words of the web app's own code; and writes the list of the texts
anew (`apps/api/markx/amharic/texts.json`).

**What does not fit is refused**, with its reason, and the others go in:

| It says | What to do |
| --- | --- |
| no such text stands in this version, or it was changed | Nothing: the new text is read anew |
| in curly brackets it must have … | Ask the founder; the page does not let this through |
| … stands in the database | A name that staff gave. It says where to change it: a category, a product's detail and its choices ("Colour", "Black") under "Catalogue setup", a delivery zone under "Delivery zones". As soon as the taken words stand there, the correction counts as taken in |
| put it in by hand | A sign in it means something in that file: write it there yourself |
| two corrections for one text | Print the list again |

It ends with 0 when every correction is in, 3 when some were refused, 2 when the list cannot be read.

## 3. Look, test, and bring it to `main` as ever

```bash
uv run ruff format .
```

Then the tests of both apps. They hold the rules that a text must still keep: an SMS fits into two
parts, the same words stand where one text names another ("press «…»"), and nothing in curly
brackets is lost. **Read the difference**: when a button gets another name, look for the texts that
name that button.

After the deployment the corrected texts count as unread once more, like every text that a
version changed: whoever reads sees them as they now stand on MarkX.

## When a text is changed in the code

`apps/api/markx/amharic/texts.json` is written by a tool, never by hand. A test says when it is out
of date:

```bash
cd apps/web && node scripts/where-texts.mjs
```

```bash
cd apps/api && uv run python -m scripts.amharic_texts
```

An Amharic text in a new shape of code is refused there until its English is found
(`apps/api/scripts/amharic_sources.py` says how).
