# Structure

Every act is in a folder by kind, year and number, as its CELEX number gives them; the Treaties are in `treaties/`.

| Folder | What it holds | Path | Example |
| --- | --- | --- | --- |
| `treaties/` | The Treaty on European Union, the Treaty on the Functioning of the European Union and the Charter of Fundamental Rights | `treaties/<name>/` | `treaties/tfeu/art-101.md` |
| `regulation/` | Regulations | `regulation/<year>/<number>/` | `regulation/2016/679/art-017.md` (the GDPR) |
| `directive/` | Directives | `directive/<year>/<number>/` | `directive/1985/374/` (product liability) |
| `decision/` | Decisions | `decision/<year>/<number>/` | |
| `agreement/`, `agreement-body-act/` | International agreements, and acts of bodies set up by them | `<kind>/<year>/<number>/` | |
| `guideline/`, `institutional-act/`, `cfsp-act/`, `jha-act/`, `concentration-decision/`, `ecsc-decision/`, `ecsc-recommendation/`, `member-states-agreement/`, `member-states-decision/` | ECB guidelines, rules of procedure, CFSP and JHA acts, merger decisions, ECSC acts, and acts of the Member States' representatives | `<kind>/<year>/<number>/` | |
| `data/` | Tables and `data/paths.json`, which maps each act id to its folder | | |
| `tools/` | The reader (`on.py`), the builder and checks | | |
| `vulnerabilities/`, `visualisations/` | Detector results and charts | | |

Each article is one file (`art-001.md`); each act folder has a `README.md` listing its provisions. The folder of an act that has ended
holds only that `README.md`, which gives its dates; its articles are in the history, and `data/acts.json` records its end.

## Layout moves

On 2026-11-10 the acts named by their id (`regulation-2016-1002/`) moved to `<kind>/<year>/<number>/`. On 2026-12-17
the 230 acts that kept a short name at the top level followed: 101 regulations and 126 directives to
`regulation/<year>/<number>/` and `directive/<year>/<number>/` (`gdpr/` is `regulation/2016/679/`), and `teu/`, `tfeu/`
and `charter/` to `treaties/`. Both moves are pure renames; no law text changed. History before a move is under the old
folder names: `tools/on.py` takes an act id (`gdpr`) or its folder and reads both, and `data/paths.json` maps each id
to its folder.
