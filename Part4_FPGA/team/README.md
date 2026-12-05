# Team FPGA implementations

This is the active FPGA integration for the team's weight-stationary baseline, output-stationary and multicore designs, plus the differential corelet's Quartus flow. Core RTL and input vectors come from [Part2_RTL/designs](../../Part2_RTL/designs/README.md). Board sequencers, self-tests, constraints, build tools and archived implementation evidence live here.

The original snapshots remain in `archive/Team_Repo/` for provenance. Running these integrated tools does not require that snapshot tree, the external team clone, its Git objects or a network connection.

```text
team/
  integration_sources.py      Verified source resolver and staging
  fpga/                      Shared corelet Quartus packager and constraints
  alpha/ax7020/
    baseline/                Team baseline board RTL, scripts and evidence
    output_stationary/       OS board RTL, scripts and evidence
    multicore/               Multicore board RTL, scripts and evidence
  alpha/quartus/
    output_stationary/       Archived corelet reports
    differential/            Archived differential-corelet reports
    multicore/               1/2/4-core packager, wrapper and reports
  results/integration-20261204/
                             Checks of this relocated flow
  work/                      Generated source stages, ROMs and build packages
  provenance.json            Original blobs, copied bytes and adapted scripts
```

## Quartus inputs

Run from the project root using a Python environment with the project's NumPy dependency. These commands validate the current inputs without invoking Quartus:

```powershell
python -B Part4_FPGA/team/fpga/scripts/prepare_course_quartus.py --design team_baseline --check-only
python -B Part4_FPGA/team/fpga/scripts/prepare_course_quartus.py --design output_stationary --check-only
python -B Part4_FPGA/team/fpga/scripts/prepare_course_quartus.py --design differential --check-only
python -B Part4_FPGA/team/alpha/quartus/multicore/scripts/prepare_mc_quartus.py --cores 2 --check-only
```

The multicore packager also supports `--cores 1` and `--cores 4`. Its check stages verified source and board patches under ignored `work/` but does not write a final Quartus package. Omit `--check-only` to create a package; run `quartus_sh -t compile.tcl` inside that package with Quartus Prime 19.1.

The corelet packager selects one architecture and its filelist at a time. The multicore top includes complete cores and SRAMs, so its resource totals are not directly comparable with a SRAM-free corelet. The original project's separate [baseline FPGA flow](../README.md) still targets its own baseline.

## AX7020 inputs and simulation

Each `alpha/ax7020/<design>/scripts/` directory provides `run_sim.py`, `run_build.py` and `run_hw.py`. The baseline and OS flows also provide trained-vector conversion. For example:

```powershell
python -B Part4_FPGA/team/alpha/ax7020/baseline/scripts/prep_trained.py --out Part4_FPGA/team/work/b-vectors
python -B Part4_FPGA/team/alpha/ax7020/baseline/scripts/gen_mem.py --vector-dir Part4_FPGA/team/work/b-vectors --out Part4_FPGA/team/work/b-mem
python -B Part4_FPGA/team/alpha/ax7020/baseline/scripts/run_sim.py --sims iverilog --trained --tag bsim
python -B Part4_FPGA/team/alpha/ax7020/output_stationary/scripts/run_sim.py --sims iverilog --trained --tag osim
python -B Part4_FPGA/team/alpha/ax7020/multicore/scripts/run_sim.py --sims iverilog --tag msim
```

Use a fresh output directory/tag for each run. The inherited Windows scripts accept `--iverilog-bin` and `--vivado-bin`; inspect `--help` to select installed tools. Generated build paths were shortened to `work/ax-baseline`, `work/ax-os` and `work/ax-multicore`; keep tags short because the Vivado 2018.3 scripts enforce the original 112-character work-path limit. No new Vivado implementation or board programming was performed during this directory integration.

## Source and board variants

`integration_sources.py` checks each staged file against the corresponding design's `provenance.json`. RTL must match its recorded Git blob. Python helper adaptations are accepted only when their hashes are explicitly listed, and appear separately in the generated source record. Text is staged with LF so the recorded vector hashes and original patch patterns remain valid on Windows.

The baseline resolves core RTL and vectors directly from `designs/team_baseline`. OS stages `designs/output_stationary`. Multicore stages `designs/multicore` and overlays the separately recorded testbench under its `supplemental/` directory.

The original multicore board flow used RTL commit `3df6c1d`; the integrated design is pinned at `68d3ad6`. A read-only Git comparison on 2026-12-04 confirmed that every selected RTL/vector path is unchanged between those commits. Generated provenance records both versions. The original SRAM explicit-wire patch and multicore registered-release-reset patch are still applied only to generated work copies. The design's original RTL files are not overwritten by board fixes.

## Evidence

[Integration checks](results/integration-20261204/summary.json) record CLI checks, six Quartus input configurations, trained-vector/ROM generation, staged source and board patches, and Icarus compilation of all three board self-tests. These checks establish that the relocated input flow works. They do not constitute fresh full RTL simulation, Quartus/Vivado implementation, training or physical board validation.

The archived `evidence/` and Quartus `run-*` files retain their original bytes, dates, source versions and measured conditions. Nested historical READMEs retain original commands relative to the team's layout; use the commands above for this integrated checkout. Broader source and contribution records are in [docs/integration/SOURCES.md](../../docs/integration/SOURCES.md).
