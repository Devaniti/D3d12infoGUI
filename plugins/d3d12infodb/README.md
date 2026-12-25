# d3d12infodb agent plugin

An agent skill that answers Direct3D 12 GPU feature support questions using [D3d12infoDB](https://d3d12infodb.boolka.dev):

- "Which GPUs support raytracing?"
- "What percentage of gamers can run mesh shaders?"
- "Will a shader that requires wave size 32 run on all GPUs?"
- "Does the RTX 3060 support DXR Tier 1.2?"

The skill downloads the database and computes each feature's value for every GPU architecture, together with Steam Hardware Survey market share. It uses the same logic as the website's Architecture Table and Can I Use pages.

Requires Python 3.8+ (standard library only).
Network access: only `https://d3d12infodbstorage.boolka.dev`.

## Install

### Claude Code
```
/plugin marketplace add Devaniti/D3d12infoGUI
/plugin install d3d12infodb@d3d12infodb
```
To update: `/plugin marketplace update d3d12infodb`.

### Codex
```
codex plugin marketplace add Devaniti/D3d12infoGUI
```
Then install `d3d12infodb` from the plugin directory in the app. To update: `codex plugin marketplace upgrade d3d12infodb`.

### Other Agent Skills hosts
Download `D3d12infoDB-skill.zip` from the [latest release](https://github.com/Devaniti/D3d12infoGUI/releases/latest), then either:
- Import the `.zip` in the agent's skill settings, if it supports that
- Extract it into the agent's skills folder, e.g. `~/.claude/skills` or `.agents/skills`, so that `SKILL.md` ends up in `d3d12infodb/SKILL.md` there

## Layout

| Path | Description |
|---|---|
| `skills/d3d12infodb/SKILL.md` | Trigger (name + description) and instructions for the agent |
| `skills/d3d12infodb/scripts/download_db.py` | Downloads/updates the database into the user cache folder |
| `skills/d3d12infodb/scripts/query_db.py` | Per-architecture values, support percentages, GPU search |
| `skills/d3d12infodb/references/*.md` | **Generated.** Property and format names for the agent to search |
| `skills/d3d12infodb/data/skill_data.json` | **Generated.** Tables used by query_db.py |
| `.claude-plugin/plugin.json` | Claude Code manifest |
| `plugin.json` | Agent Plugins / Codex manifest |

Marketplaces are at the repo root: `.claude-plugin/marketplace.json` (Claude Code) and `.agents/plugins/marketplace.json` (Codex).

## Maintenance

- Regenerate the generated files after changing the website's feature lists, property names, value mappings, architecture classification (`arch_classifier.mjs`), release dates or Steam market share data. Run `generate-skill-data.ps1` in `source/frontend`.
- `query_db.py` ports logic from `report_container.mjs`, `arch_classifier.mjs` and `website_can_i_use.mjs`. Code comments marked "Keep in sync with ..." point to the originals. Update them together.
- Bump `version` (semver) in **both** `.claude-plugin/plugin.json` and `plugin.json` on every change. Installed plugins only update when the version changes. Don't set a version in the marketplace files.
- After every change, also update the archive hosted at `https://d3d12infodbstorage.boolka.dev/D3d12infoDB-skill.zip`: run `build_scripts/upload_skill.ps1`.
- The website points AI agents to the hosted archive from `llms.txt` (`source/frontend/assets/txt`), `ai_agents_head.html` and `header.html` (`source/frontend/assets/html_website`). If the URL changes, update all three and rebuild the website.
- Validate with `claude plugin validate --strict .` (repo root) and `claude plugin validate --strict plugins/d3d12infodb`.
