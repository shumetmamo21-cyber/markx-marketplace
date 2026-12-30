# One image that GitHub really signed

The rehearsal cannot sign images as GitHub does: only a workflow that runs on GitHub can. So the program that proves an image on the
server (`../../ready-images.sh`, D-194) is tried with one that somebody else published and GitHub signed on 30 December 2026: the
description of a public image of `renovatebot/renovate` (`image.json`, of its content nothing), and the signed statement about it
(`proof.json`, with its description `proof-manifest.json`), exactly as GitHub's registry gives them to everybody. `serve.py` gives them
out as a registry would, under any name, and can change them on the way.
