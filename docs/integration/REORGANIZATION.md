# Portfolio integration — 2026-12-04

The team's accelerator extensions now live in functional project directories. The original maintained baseline, upstream snapshots and archived evidence are retained.

The integration destination is the personal project at `F:\projects\zynq_research\ECE284_Team_Last_Legendary_Minute`. The team clone at `F:\projects\zynq_research\ece284-final-project` and its GitHub repository are read-only sources for this work; integration edits are made in the personal project.

## Directory decisions

- `Part1_VGGnet` becomes `Part1_Models`. VGG16 keeps its existing software structure; actual BERT-tiny code is added under `bert_tiny/`.
- NLP model code, integer mapping and instruction generation stay together as a reproducible workload package. Its core RTL comes from `Part2_RTL/designs/team_baseline/`.
- OS, multicore and differential processing are independent designs under `Part2_RTL/designs/`. Each retains `hardware/{rtl,tb,filelists}`; duplicate module names are isolated by design.
- `Part3_TB` and `Part4_Verification` are merged into `Part3_Verification`: testbenches, filelists, golden models, vectors, result checkers and submission packaging share one package. Its `run.py` and `run_design.py` expose the baseline and integrated hardware regressions.
- Team board and Quartus flows belong under `Part4_FPGA/team/`, with computation sources resolved from the integrated designs.
- The FPGA directory was renamed from `Part5_FPGA` to `Part4_FPGA`, including its original baseline and integrated team flows. The four functional stages are now Models, RTL, Verification and FPGA.
- Alpha2 streaming RTL and filelists live in `Part2_RTL/designs/pipelined`, its TB/regression in `Part3_Verification/pipelined`, and its Quartus flow in `Part4_FPGA/pipelined`. Alpha3 board logic, constraints and tools live in `Part4_FPGA/ax7020`.
- All Alpha1–6 course explanations are in `docs/part6`; the differential course index is in `docs/part8`. The old top-level Part6 and Part8 directories have been removed.
- New presentation material belongs in `Part5_Presentation_Report/team_materials/`. The personal and team progress reports differ and are retained separately.

## Source and evidence policy

The five original team snapshots and their manifest are unchanged, now under `archive/Team_Repo`. Integrated copies have their own provenance records. RTL logic is preserved; runner/path adaptations are recorded separately. Board flows retain their documented SRAM-port and multicore reset patches, applied to generated copies. The final extension/archive relocation and its checks are recorded in [EXTENSIONS_REORGANIZATION.md](EXTENSIONS_REORGANIZATION.md).

Frozen results, source-manifest hashes and historical paths are not rewritten as new experiments. Active loaders resolve the former `Part1_VGGnet/` prefix to the renamed directory while retaining original content checks.

Remote heads were checked read-only against the supplied team GitHub repository. The newer `main` and `alpha-nlp` commits add presentation material; hardware and NLP code match the pinned snapshots. See [sources](SOURCES.md) and [the update record](team_update_20261204.json).

## Name and contribution scope

The project title is **Versatile and Scalable Systolic Array Accelerator**. Versatility refers to CNN and transformer workload mapping and the available dataflow variants; scalability refers to parameterized multicore execution. Architectures are selected at build time and workloads use their corresponding control schedules.

This is an integrated team project. The source history includes personal implementation and imported team model/RTL work. Resume claims should follow the contribution records: importing or packaging an architecture differs from originally designing it.

## Validation

Commands, results and limits are recorded in [VALIDATION.md](VALIDATION.md). Archived FPGA timing/power and full-sentence NLP results keep their original dates and conditions. Directory integration does not establish new training or physical board measurements.

The verification merge and its validation are recorded in [VERIFICATION_MERGE.md](VERIFICATION_MERGE.md). The personal checkout is now on `main`: the former branch commit was already included in the remote main merge, and the matching file trees allowed all uncommitted changes to be retained during the switch. Future work in this personal project proceeds directly on `main` at the owner's request.

Pre-edit copies of affected top-level documentation remain locally under `docs/integration/work/before-20261204/` (Git-ignored). After validation, the owner authorized committing the reorganization and pushing the personal repository's `main`; the team repository remains a read-only source. Earlier validation records retain their pre-publication status and timestamps.
