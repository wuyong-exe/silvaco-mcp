# silvaco-mcp

English | [简体中文](README.zh-CN.md)

> **Status: Beta (`v1.0.0-beta.1`)** — capability boundaries for the v1.0 line are frozen, but only maintainer-side tests and an independent audit have been performed so far; external field testing is still pending. APIs, CLI flags, and skill layout may change before a stable `v1.0.0` release.

A tool layer that lets an AI agent **independently drive a full Silvaco TCAD simulation loop**: given a requirement, it writes the deck, submits the run, reads results, renders figures, and leaves an auditable evidence trail.

It ships in two forms — an **MCP Server** (for agents) and a **CLI** (for humans and scripting) — plus a separately distributable **Skill layer** that encodes the methodology: how to design experiments and how to judge whether a result is trustworthy.

> This project is not affiliated with, endorsed by, or sponsored by Silvaco Inc. and contains no Silvaco software, license files, license keys, or simulation outputs. Silvaco, Atlas, Athena, TonyPlot, and DeckBuild are trademarks of their respective owners. Third-party references are listed in [NOTICE](NOTICE); see [DISCLAIMER.md](DISCLAIMER.md) for the full independence, trademark, non-circumvention, and liability disclaimer.

> **Security warning**: `run_deck` executes a caller-supplied deck with your user privileges — equivalent to running an arbitrary simulation script. Treat prompts, decks and outputs as untrusted input; prompt injection can induce arbitrary deck execution. Do not expose this MCP server to untrusted agents or networks; use it only in a trusted local environment. See [Security boundary](#security-boundary).

---

## Why this exists

The hard part of TCAD is not "knowing where to click in DeckBuild" — it is **experiment design and result judgment**:

- A single run takes minutes to hours, so **an agent cannot afford to learn by trial and error**. It needs probes before full runs, and correctness by construction rather than by iteration.
- "It ran" is not "it is right". A result produced with the wrong mesh or model is numerically valid but physically wrong, so verification has to be auditable.
- Automated runs **rarely have an external benchmark** — the benchmark itself must be produced manually, which defeats the point of automating. Verification therefore has to rest on four layers that need no external reference: reproducibility, structural self-checks, physical self-consistency, and analytic comparison.

So the positioning is: **the execution layer is the foundation; the physics methodology is the moat.** The MCP layer handles reliable execution plus the evidence chain; the Skill layer holds experiment-design and verification knowledge.

Design rationale and measured evidence are in [DESIGN.md](DESIGN.md). For capability boundaries, [skills/COVERAGE.md](skills/COVERAGE.md) is the single source of truth.

---

## Quick start

**Requirements**: Python ≥ 3.10; depends on `numpy`, `matplotlib`, and `mcp>=1.27,<2`.
**Parsing and rendering do not require Silvaco.** Only actually running a simulation needs a locally installed and licensed Silvaco.

```bash
# 1) Install
python -m venv .venv
.venv/Scripts/python -m pip install -e ".[dev]"     # Windows
# .venv/bin/python -m pip install -e ".[dev]"       # POSIX

# 2) Probe the environment (do this first)
python -m silvaco_mcp detect
# → install root, example library and its source, solver versions, license status,
#   compute resources; anything missing is reported in `issues` with an actionable hint

# 3) Run a deck
python -m silvaco_mcp run deck.in --case mycase --wait

# 4) Read results (curves / structure / PNG / evidence envelopes)
python -m silvaco_mcp results --case mycase
```

As an MCP Server (stdio):

```bash
silvaco-mcp            # or python -m silvaco_mcp.server
```

---

## Features

### Parsing (pure Python, no Silvaco required)

| Input | Support |
|---|---|
| `.log` | DC curves; AC small-signal (`analysis="ac"`, S/Y parameters read by code); transient (`analysis="transient"`, default x-axis is code 61, Time) |
| `.str` | 2D structures; Athena 1D `Coord1D` depth profiles; Atlas 3D `mesh three.d` layered structures |
| External artifacts | `results.final`, `.dat`, `.exp` experimental data |

**Unknown field codes are always kept as `code:<n>` — semantics are never guessed.** Guessing wrong silently produces results that look plausible but are physically incorrect.

### Rendering (TonyPlot-style layout)

Curve PNGs, 2D field contour / material maps, 1D depth-profile plots, 3D per-z-layer slice images.

### Execution

- Environment probing (install root / example library / license / compute), deck static checks (lint, no execution)
- Case workspaces, asynchronous jobs, status queries, cancellation, timeouts (processes are not killed by default, to avoid dirty state)
- **Explicit-point-set parameter sweeps**: `plan_sweep` → `run_sweep` → `sweep_results` (one record per point, sharing a `sweep_id`)
- **Explicit cross-solver staged execution**: `athena → atlas` only (`plan_deck` / `run_pipeline`); implicit handoffs are injected as `mesh infile=` and remain fully auditable
- Surface-profile primitive: `surface_profile` (2D, sampling scheme is mandatory)

### Evidence chain

Every number carries its provenance. This is what separates the project from "dumping a pile of numbers":

```
ExperimentRecord  →  per run: deck sha256, artifact sha256, solver version, job linkage
ValueEnvelope     →  per derived value: source / recipe and version / inputs + sha256
                    / params / assumptions / verification / residuals
```

- **Tamper resistance is a machine assertion**: change one byte of an input file and the corresponding envelope is automatically downgraded to `failed`.
- **Agent-computed values can only be recorded as `unverified`.** A "passed" status is reserved for built-in recipes that can be recomputed by machine — otherwise the contract degenerates into self-certification.
- Four built-in recipes: diode ideality factor, silicon consumption ratio, oxide thickness comparison, MOS Vt.

### Skill layer (`skills/`, separately distributable)

- **core**: eight-step workflow + **capability-boundary gate** (G1–G5 / R1–R5) + evidence chain + structure exports + probe / controlled degradation
- Three domain packs: `athena-process` (oxidation / etch / CMP / 1D), `atlas-dc` (DC / AC / transient / 3D), `pipeline` (athena→atlas)
- **Probe before the full run** (`probe_of` links a probe to its full run) + **controlled degradation** (on non-convergence, walk a fixed single-variable sequence; if it still fails, ask a human)

---

## MCP tools

| Tool | Purpose | Side effects |
|---|---|---|
| `detect_silvaco` | Install root, example library and its source, versions, license status, compute | Read-only (may run `-h`) |
| `check_deck` | Deck static check (lint, no execution) | Read-only |
| `run_deck` | Submit a deck to a case workspace and run it asynchronously; `mode=probe` is only a label, `probe_of` links probe and full run | Starts a process, uses compute |
| `plan_deck` / `run_pipeline` | Explicit staged plan and execution for `athena → atlas` | `run_pipeline` starts a process |
| `get_job_status` / `cancel_job` | Job state, stdout tail, failure diagnosis / terminate a running job | Read-only / kills process |
| `read_results` | extract scalars + curves + structures + PNGs (with result-contract envelopes) | Read-only (writes PNGs into the case directory) |
| `record_values` | Record agent-computed derived values (forced to `unverified`, input hashes archived) | Writes records |
| `plan_sweep` / `run_sweep` / `sweep_results` | Explicit-point-set sweep plan, execution, result matrix (each cell carries `verification`) | Writes plan / starts processes / writes matrix |
| `surface_profile` | 2D surface profile h(x) and interval statistics (a math primitive, not a physical metric) | Writes CSV |

Resources: `silvaco://install`, `silvaco://config`.

---

## CLI

Shares the same capabilities as the MCP layer, for debugging and scripting.

```bash
# Environment and static checks
python -m silvaco_mcp detect --json
python -m silvaco_mcp check deck.in

# Single run and results
python -m silvaco_mcp run deck.in --case mycase --wait
python -m silvaco_mcp status [job_id]
python -m silvaco_mcp results --case mycase --json

# Probe (linked to the full-run job or the full-run deck's sha256)
python -m silvaco_mcp run probe.in --case mycase --mode probe \
    --probe-of <full-run job_id or full-run deck sha256> --wait

# Parameter sweep (explicit point set, no Cartesian product)
python -m silvaco_mcp sweep-plan base.in --case mycase --points points.json
python -m silvaco_mcp sweep-run --sweep <sweep_id> --wait
python -m silvaco_mcp sweep-results --sweep <sweep_id>

# Cross-solver staging
python -m silvaco_mcp plan deck.in --case mycase
python -m silvaco_mcp pipeline deck.in --case mycase --wait

# Inspect artifacts directly
python -m silvaco_mcp inspect out.log --x 2 --y 20 --png iv.png
python -m silvaco_mcp inspect out.str --field 115 --png doping.png
python -m silvaco_mcp inspect three_d.str --png slices/ --z-layer 8

# Surface profile and recording computed values
python -m silvaco_mcp profile --case mycase --x-range 0 3 1201 --interval 0 1
python -m silvaco_mcp record --case mycase --file values.json
```

<details>
<summary>Conventions and common pitfalls (click to expand)</summary>

- **`profile --interval` is a closed interval.** For an open-interval definition, shrink the endpoints inward — e.g. if the spec asks for x∈(1,2), pass `1.0001 1.9999`, otherwise the wall top at the endpoint is counted into the extrema.
- **`profile` requires a sampling scheme.** Choose exactly one of `xs` / `x_range` / `x_step` / `mesh_nodes`. **Mean-type statistics depend on the scheme** — on a non-uniform mesh, `mesh_nodes` and a uniform scheme can differ by several percentage points. Extrema are unaffected.
- **3D slices are not rendered by default.** `--z-layer <n>` is mandatory (1-based, matching the `Z` record indices), producing `slice-materials-z<n>.png` and `slice-field-z<n>.png`. **Material maps may be identical across layers** (a layered 3D structure carries only one cross-section of material data); only field maps are recomputed per layer.
- **`sweep-plan --points`** accepts a JSON file or inline JSON. The returned `points[].deck` is relative to `sweeps/<sweep_id>/`, and each point's case name is `<sweep_id>-<point name>`.
- **Structure output names must be bare filenames.** Athena **does not error** on a `structure outf=` containing a directory — exit code 0, but the file is never written. Always confirm the artifact actually exists after a run; do not rely on job state alone.

</details>

Case workspace layout:

```text
cases/<case>/
  <deck>.in          input deck
  *.log / *.str      solver artifacts
  logs/<job>.out     stdout + stderr
  job-<id>.json      job record (state can be recovered from this)
  record-<id>.json   experiment record / evidence-chain envelopes
  results/           PNG output
```

---

## Configuration

| Variable | Meaning | Default |
|---|---|---|
| `SILVACO_HOME` | Silvaco install root | Auto-probed from common paths |
| `SILVACO_EXAMPLES` | Example library root (the `examples` directory) | `<install root>/examples` or auto-probed |
| `SILVACO_WORKSPACE` | Case workspace root | `./cases` |
| `SILVACO_MAX_CONCURRENCY` | Concurrent simulations | Auto-suggested, capped at 2 |
| `SILVACO_JOB_TIMEOUT` | Per-job timeout (seconds) | `3600` |
| `SILVACO_MAX_RETRIES` | Retry limit for process-start failures (solver failures are not retried) | `2` |

**The install root and the example library are two independent paths** and must be configured separately.

**The example library is an optional knowledge source.** When it is missing, running an existing deck is unaffected; only writing a new deck needs it — in which case R4 applies and the user is asked for a reference deck. **Paths are never guessed and examples are never invented.**

---

## Capability boundaries

Full boundaries and evidence anchors are in [skills/COVERAGE.md](skills/COVERAGE.md) and [DESIGN.md](DESIGN.md). **Only the easiest traps are listed here.**

### Hard limits

- **Only Atlas / Athena are supported**, plus explicit `athena → atlas` staging (the launcher runs one tool at a time). Other solvers (devedit / victory / mocasim / quest, etc.) are rejected in multi-solver decks.
- **`extract` is unavailable.** It is interpreted by DeckBuild and is **silently ignored** under the launcher path (no `results.final` / `.dat` is produced). Alternatives: parsing external artifacts, the four built-in recipes, and explicit-point-set sweeps.
- **`loop` / `assign` are unavailable** for the same reason; use `plan_sweep` with an explicit point set.
- **Exit codes are not trustworthy.** The launcher returns 0 even on failure; success is judged from failure/termination signatures in the output (Atlas prints `finished at`; **Athena prints nothing on success**).

### Status tiers: do not mistake "can read" for "can write"

| Status | Meaning |
|---|---|
| **Validated** | Has numeric anchors + tests and **can stand behind physical conclusions** — decks may be written directly |
| **Read-validated** | Artifacts are correctly parsed / classified / rendered and primitives work, with anchors + tests; **but this does not cover the physical correctness of newly written decks** |
| **Partially validated** | Only one anchored example |
| **Unvalidated** | No anchor; a reference deck is required (R4) |
| **Unsupported** | Solver / statement / geometry model is out of scope |

Currently: **Validated** (thermal oxidation, diode I-V, MOS Id-Vg, 1D structures) / **Read-validated** (AC, transient, 3D, `.exp`) / **Partially validated** (etch, CMP — local acceptance materials not included, so not externally reproducible; implant, diffusion, pipeline) / **Unvalidated** (lithography, stress, breakdown, optoelectronic-beam-thermal-mixedmode).

> **"Read-validated" does not mean newly written decks in those areas have physical backing.**
> The latter still requires a recipe or a reference deck; derived values stay `unverified`.

### Per-dimension limits

- **1D** (Athena `Coord1D`): depth profiles are supported; **surface profiles are not** (`surface_profile` rejects explicitly).
- **3D** (Atlas `mesh three.d`): parsing, summaries, and per-z-layer slice rendering are supported; **no volume rendering, isosurfaces, or surface metrics** (`surface_profile` rejects explicitly).

---

## Testing

```bash
# Offline tests (no Silvaco required)
pytest -m "not corpus and not silvaco"

# Real-corpus regression (requires a local example library)
SILVACO_EXAMPLES=<examples root> pytest -m corpus

# Local installation / end-to-end tests (requires a working install and license)
pytest -m silvaco
```

The repository contains no Silvaco-generated files. Without a local install or example library, the relevant tests skip cleanly and explain how to configure them.

---

## Packaging the Skill layer

Keep the relative directory structure of `skills/` to copy it wholesale into a client skill directory that supports `SKILL.md`, or zip it for distribution:

```text
skills/
  COVERAGE.md                    capability coverage registry (authoritative boundary)
  README.md                      skill package notes and loading
  silvaco-core/                  entry: workflow + gate + evidence chain + structure exports + probe/degradation
    SKILL.md
    references/                  workflow / gate / evidence / structures
                                 probe-and-degrade / examples-search
    scripts/                     classify_request.py / find_examples.py
  silvaco-athena-process/        process pack: oxidation / etch / CMP; 1D reading
  silvaco-atlas-dc/              device pack: DC I-V / Vt; AC / transient / 3D reading and slicing
  silvaco-pipeline/              explicit athena → atlas staging
```

- `SKILL.md` frontmatter carries `name` and `description`.
- Domain packs reference `../silvaco-core/references/...` by **relative path**, so copy the packs together and preserve the structure.
- The two scripts under `scripts/` run standalone (no dependency on the `silvaco_mcp` package); actually running simulations or reading results requires installing this Python package.
- After packaging, `COVERAGE.md` remains the single capability boundary.

---

## Security boundary

`run_deck` executes a caller-supplied deck, which is **equivalent to running an arbitrary simulation script with the current user's privileges**. Treat prompts, decks and generated outputs as untrusted input: prompt injection can induce arbitrary deck execution. This service should only be used in a trusted local environment and must not be exposed to untrusted agents or networks without an external sandbox and access control.

---

## Repository layout

```text
src/silvaco_mcp/
  ssf.py log.py structure.py fields.py   parsing layer
  render/ analytic/                      rendering and analytic comparison
  config.py                              runtime configuration and path resolution
  exec/                                  probing, checks, workspaces, jobs, execution, sweeps,
                                         evidence chain, result reading
  server.py                              MCP entry point
  cli.py                                 command-line entry point
docs/FORMAT.md                            measured format and execution-chain findings
skills/                                   Skill layer (capability boundary + workflow + domain packs)
tests/                                    offline tests and fixtures
DESIGN.md                                 design rationale, measured evidence, and the v1.0 wrap-up section
NOTICE                                    third-party references and license notices
```

---

## Versioning

- Documentation release version: **v1.0.0-beta.1** (prerelease; capability boundaries and the deferred list are in the "v1.0 wrap-up" section of [DESIGN.md](DESIGN.md)).
- The **package version in `pyproject.toml` is `1.0.0b1`**, aligned with the `v1.0.0-beta.1` prerelease tag. A stable `v1.0.0` will follow after external field validation.

---

## License

[MIT License](LICENSE) © 2026 wuyong-exe.
Third-party references (TonyPlotPy, MIT) are in [NOTICE](NOTICE).
Independence, trademark, non-circumvention, and liability disclaimers are in [DISCLAIMER.md](DISCLAIMER.md).
