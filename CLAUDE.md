# CodingChronicles

Separate apps in one repo. Each app's README says what it does.

- Discord bot: read `Discord_Bot/GEMINI.md` before changing it.
- `Messager/`, `Probability Calculator/` and `DevysAutomation/StellarGames/`: run `python -m pytest` inside the app's folder. Their Windows exe is committed next to the code, and `build.bat` rebuilds it on Windows, so a code change reaches the download only after a rebuild.
- This repo is public. Keep `.env`, `*.key` files, tokens and server data out of commits.

## Agent skills

Skills come from the "Skills For Real Engineers" plugin (https://github.com/mattpocock/skills).

### Issue tracker

Work is tracked in this repo's GitHub Issues. See `docs/agents/issue-tracker.md`.

### Triage labels

The five default labels. See `docs/agents/triage-labels.md`.

### Domain docs

Single-context: one `GLOSSARY.md` and `docs/adr/` at the root, created when first needed. See `docs/agents/domain.md`.
