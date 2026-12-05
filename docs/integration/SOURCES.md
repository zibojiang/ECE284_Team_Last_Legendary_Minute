# Integration sources and contribution boundaries

Checked on **2026-12-04 (America/Los_Angeles)**. This document records the source of the accelerator project's integrated team designs. The machine-readable comparison, full commit IDs, file hashes and copy decisions are in [team_update_20261204.json](team_update_20261204.json).

## Source repositories and versions

The team source is [CreamPumpkinCat/ece284-final-project](https://github.com/CreamPumpkinCat/ece284-final-project), with the local clone at `F:\projects\zynq_research\ece284-final-project`. The integration task read the local commits and independently checked the remote branch heads with `git ls-remote --heads`. These heads matched the local remote-tracking refs.

- `alpha-nlp`: `78805705812b679b2a7524878058ed3a7a5b90b5`; the previously imported `Team_Repo/onboard` snapshot is `4379cbc773dbb2e77a6c6953107ad4361f6263aa`.
- `main`: `c561c788b677127b14c7ad7183db6fa8ce27af5c`; the previous source marker was `5eaec06cc367c0422d9ae9f81f87d8254f5d5d7c`.
- `alpha-ax7020-onboard`: `cd0cf66a9a17065327158e634dcacedb25b0f955` (unchanged).
- `output_stationary`: `246b858d1b335b7dd265fcf6f9a9ce4a49414663` (unchanged).
- `alpha-scalable-multicore`: `68d3ad6aa78e2198ff92455ca0bfdd6a51f987a6` (unchanged).
- `multicore-testbench`: `0dd7d0ae9afbb2518b2aaa52862e56470b185d67` (unchanged).
- `part2-differential`: `e426b92339a62ee21fc5d0ba260b87be7fb4e248` (unchanged).

The newest changes add the progress report and poster to `main` and `alpha-nlp`. The latter also reorders the board-validation and NLP blocks in `alpha/poster_tables.md` and labels them Alpha 5 and Alpha 4. **These updates contain no additional RTL, NLP model, or mapping implementation.** The substantive integration work reorganizes the designs already present in the pinned team snapshots into maintained project directories.

The original [Team_Repo manifest](../../Team_Repo/manifest.json), source snapshots and archived evidence remain unchanged. New integration adapters record their source separately; they do not replace the hashes of the original designs or imply that historical measurements were rerun.

## Latest presentation materials

- [Team progress report](../../Part7_Presentation_Report/team_materials/ECE284%20Progress%20Report_Last%20Legendary%20Minute.docx): the latest team file is **12,215 bytes**, SHA256 `a17b8b3b4b3a199858a640fb7375056f0f5593200e3e2071509b2010a59a2947`. It was copied separately because the existing personal root report is a different **10,841-byte** file, SHA256 `c950c6f0a1e630151280533ce2b61c0d843396a4dbd283d5edc736dd38cb2f08`. The personal report was retained without modification.
- [Root poster](../../Final%20v10-ECE284_Project_Poster_36x27.pdf): already identical to both latest team branches, SHA256 `8e211bfe349616874c6376fcfe34a085e9ab11d6292056839b05cefe8902f8f2`. It was not copied or rewritten.
- [Latest poster tables](../../Part7_Presentation_Report/team_materials/poster_tables.md): copied byte-for-byte from `alpha-nlp` at `7880570`, SHA256 `9a43e9c42aac54a48b164fca75184b49e412824023e439689a833d41c08621b2`. Relative source names inside this historical table retain the team repository's layout; consult the integrated directory guides when following them.

## Design provenance and authorship

The project contains two distinct RTL baselines: the original `Part2_RTL/rtl` implementation and the team's baseline underlying output-stationary, multicore, differential processing and NLP mapping. Directory integration does not make their module interfaces, arithmetic widths, timing, power or cycle counts interchangeable.

Git path history gives the following source evidence:

- Output-stationary PE and array: `Chandler Chen` in the `output_stationary` branch.
- `scalable_core.v`: `yiming-lu` in `alpha-scalable-multicore`.
- Differential testbench: `Chandler Chen` in `part2-differential`.
- The `multicore-testbench` branch's `hardware/tb` history includes `Chandler Chen`, `CreamPumpkinCat` and `wuwlwuwl`; this broad directory history should not be read as a per-file assignment.
- `alpha/nlp`: `zbjiang525` in `alpha-nlp`.

Commit authors identify recorded history, not a complete account of design, review, integration or lab work. Existing [source notes](../SOURCES.md) also record that Part1 was replaced with a teammate's implementation on 2026-10-31. A resume can describe the overall team accelerator and then state the owner's actual architecture, implementation, validation or integration contribution. Merely importing a design does not establish personal authorship of it.

## Preserved evidence and notices

Archived simulation logs, implementation reports and board evidence retain their original measured scope and source version. A relocated script passing a packaging or source check is not a fresh Quartus or Vivado implementation, model retraining, or new board measurement.

The root MIT license is retained. The source team branch has no top-level `LICENSE`, `COPYING`, `AUTHORS` or `CONTRIBUT*` file in the inspected tree. No broader license is inferred from that absence. Imported team code and course-derived files retain their provenance and existing notices; this integration does not reclassify external course material as personal original work.
