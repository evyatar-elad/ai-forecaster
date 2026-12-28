---
name: verify
description: Check the forecaster (site, Telegram, widget, alerts) the way its user meets it. Use BEFORE pushing any change under forecaster/ or static/, after deploying it, and whenever the user asks to check, verify or says something contradicts itself.
---

# Verify the forecaster

The unit tests only cover what was thought of in advance. The goal here is to find what the user would
find: contradictions, wrong times or strength, too many messages, text that means nothing. Try to break
the change, do not try to confirm it. Talk to the user in Hebrew, including progress lines.

Setup: a Python with `requirements.txt` installed (in a cloud session: a venv in the scratchpad).
`OUT` = a folder in the scratchpad, never inside the repo. Nothing here sends messages.

## 1. Before pushing
1. **Tests:** `for f in test_*.py; do python $f || echo FAILED $f; done`
2. **Real rainy days:** `python tools/replay.py 2026-12-28` (and the 2-3 latest rainy days; `--key katamon`
   for Jerusalem). Read the messages in order as the person who gets them:
   - Does one contradict the previous one, or the site headline printed above it?
   - Is the strength true at the time it names, not an hour later?
   - More messages than before the change? Compare with the old code (`git stash` or a `git worktree`).
   - Did a useful warning disappear? Fewer messages is not automatically better.
   "frozen forecast" on 28/12 until 17:16 is in the logged data itself (a bug fixed that evening).
   If the change touches how the forecast is made (`radar.py`, `ims_*.py`, `fill_near`, `merge_radars`),
   replay does not cover it: use `test_radar.py` and `nowcast-diag.yml`.
3. **Awkward situations:** `python tools/scenarios.py OUT`. Read every headline aloud: would you understand it
   on a phone in the street? Add a scenario for whatever this change is about.
4. **Look at it:** `node tools/shots.js OUT`, then open the relevant `*-phone.png` and `*-desk.png` with Read.
   Really look: cut text, black icons, graph not matching the headline, a card saying something else.
5. **Both regions:** everything above for Tel Aviv and for Jerusalem.
6. **Rules in CLAUDE.md:** plain words, no riding or umbrella talk on dry days, no names, addresses or
   coordinates in any built file.

A fault caused by the change: fix it and start again from 1. An older fault: tell the user, do not fix
without approval.

## 2. After pushing
1. Changes under `forecaster/`, `.github/workflows/` or `requirements.txt` need a restart of the bot: see the
   restart lesson in CLAUDE.md (list ALL runs, cancel the old one, the new one must be in_progress on the new sha).
2. Wait for one publish, then check https://weather.evyatar-elad.com/api/home.json is fresh and compare
   its headline with the page.
3. On the next rain: `python tools/rain_check.py <from> <to>`.

## 3. Report (short, in Hebrew)
What was checked, what was found, what was fixed, and **what could not be checked** (no rain, no old data).
Never write "everything works" about a part that was not run. When the user reports a fault, first reproduce it
here, and leave behind a scenario or a test that would have caught it.
