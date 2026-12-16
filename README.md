<p align="center">
  <img src="styles/icons/foxlab_logo.png" alt="FoxLab Logo" width="84" />
</p>

<h1 align="center">FoxLab WorkflowHub</h1>

<p align="center">
  Lightweight internal Streamlit web hub hosting modular bioinformatics applications for sequencing workflows and variant visualization.
</p>

---

## Applications

| Application | Type | Environment / Backend | Description |
| --- | --- | --- | --- |
| **AmpliconFlow** | External pipeline | `pipelines/AmpliconFlow` + `ampliconflow_base` Conda env | FASTQ-based sample sheet preparation, paired/separate FASTA & BED target assignment, ResPro database selection, Snakemake dry-runs and detached full runs, live monitoring, and interactive HTML report viewing. |
| **Illumina Sample Sheet Generator** | Built-in | `hub_env` | MiSeq i100 Series v2 sample sheet builder with an interactive 96-well plate selector, 2-channel color-balance guidance, and BCL Convert validation. |
| **virHEAT** | Built-in | `hub_env` (includes `virheat`) | Multi-sample VCF variant-frequency heatmaps with automatic reference FASTA matching, GFF3 gene annotations, hierarchical clustering, and inline preview/export. |
| **ResistanceProfiler Online** | External link | Browser only | Direct launcher link to the external viral antiviral resistance profiling portal. |

> Built-in applications are always available in the WorkflowHub UI. External pipeline apps (currently **AmpliconFlow**) are installed optionally via `install.sh`.

---

## Interface Overview

### WorkflowHub Home

![FoxLab WorkflowHub Home](docs/images/workflowhub_home.png)

### AmpliconFlow

![AmpliconFlow Layout](docs/images/amplicon_flow.png)

### virHEAT

![virHEAT Layout](docs/images/virheat.png)

---

## 1. Installation & Workspace Setup

### Prerequisites

- **Linux** host (or macOS/WSL for local testing)
- **`git`** (for cloning WorkflowHub and external pipelines)
- **Conda / Miniconda** (for creating the isolated UI and pipeline environments)

### Quick Start

1. Move into your desired workspace root directory and clone `WorkflowHub`:

   ```bash
   mkdir -p ~/workflowhub_workspace && cd ~/workflowhub_workspace
   git clone https://github.com/the-foxlab/WorkflowHub.git
   ```

2. Run the interactive installer from the workspace root (or pass a target directory path):

   ```bash
   ./WorkflowHub/install.sh
   # Or install into a specific directory:
   ./WorkflowHub/install.sh /path/to/workspace
   ```

### Interactive Installer Prompts

`install.sh` guides you through three questions instead of requiring complex CLI flags (press **Enter** to accept the default shown in brackets):

1. **`Install apps (all/some/none) [all]:`**
   - **`all`** — Clones all external pipeline apps (currently **AmpliconFlow** into `pipelines/AmpliconFlow`).
   - **`some`** — Prompts `(y/n)` separately for each installable pipeline app.
   - **`none`** — Skips cloning external pipelines. Choose this if you only want the built-in apps (**Illumina Sample Sheet Generator**, **virHEAT**, **ResistanceProfiler Online**) or already have pipelines installed in another location.

2. **`Create Conda envs for WorkflowHub and installed apps (...)? (y/n) [y]:`**
   - **`y`** — Creates the Web UI Conda environment (`hub_env`, which also provides `virheat`) and the dedicated Conda environment for each selected pipeline app (e.g., `ampliconflow_base` when **AmpliconFlow** is selected). If you chose `none` for apps, answering `y` creates only `hub_env`.
   - **`n`** — Skips Conda environment creation (choose this if you manage environments yourself).

3. **`Create standard folders? (y/n) [y]:`**
   - **`y`** — Creates the standard `pipelines/`, `input/`, and `results/` folder layout and seeds `input/amplicon_flow/config.yaml` from the pipeline's default config if missing.
   - **`n`** — Skips creating workspace folders. Choose this if you already have your own directory layout and plan to pass custom paths to `run_ui.sh`.

> **Safe to re-run (idempotent):** `install.sh` never overwrites existing files, configs, directories, git repositories, or Conda environments. You can re-run it at any time to add an app, create missing folders, or build missing Conda environments.

### Standard Workspace Directory Layout

When standard folders are created, your workspace looks like this:

```text
<workspace_root>/
├── WorkflowHub/                         # This repository (Streamlit Web UI)
├── pipelines/
│   └── AmpliconFlow/                    # Cloned AmpliconFlow Snakemake pipeline
├── input/
│   └── amplicon_flow/
│       ├── config.yaml                  # Active workflow configuration (seeded once)
│       ├── fastq_files/                 # Sequencing run folders / FASTQ inputs
│       ├── fasta_references/            # Reference FASTA files (shared with virHEAT)
│       ├── bed_files/                   # Amplicon target BED files
│       ├── respro_databases/            # ResistanceProfiler databases
│       └── sample_sheets/               # Saved AmpliconFlow sample sheets
└── results/
    └── amplicon_flow/                   # Pipeline run outputs & HTML reports
```

<details>
<summary><strong>Manual Conda Setup &amp; Installer Environment Overrides</strong></summary>

To create the two separated Conda environments manually:

```bash
conda env create -f WorkflowHub/hub_env.yaml
conda env create -n ampliconflow_base -f pipelines/AmpliconFlow/workflow/envs/base.yaml
```

Optional environment variables recognized by `install.sh`:

| Variable | Default | Purpose |
| --- | --- | --- |
| `WORKFLOWHUB_UI_CONDA_ENV` | `hub_env` | Conda environment name for the WorkflowHub Web UI |
| `WORKFLOWHUB_SNAKEMAKE_ENV` | `ampliconflow_base` | Conda environment name for AmpliconFlow Snakemake |
| `AMPLICONFLOW_REPO_URL` | `https://github.com/the-foxlab/AmpliconFlow.git` | Alternate Git URL or local clone source for AmpliconFlow |

</details>

---

## 2. Start the Web UI on the Linux Server

Run bound strictly to `127.0.0.1` (default port `8501`, or pass any free port):

```bash
./WorkflowHub/run_ui.sh 8501
```

### Optional: Custom Project Structure at Startup

If you skipped creating the standard folders (or keep your data elsewhere), all workspace paths can be overridden at startup via CLI flags, `WORKFLOWHUB_*` environment variables, or `--project-config <yaml>`:

```bash
./WorkflowHub/run_ui.sh 8501 \
  --snakefile /path/to/workflow/Snakefile \
  --input-dir /path/to/input \
  --results-dir /path/to/results
```

<details>
<summary><strong>Supported startup flags &amp; environment variables</strong></summary>

| CLI Flag | Environment Variable | Description |
| --- | --- | --- |
| `--workspace-root` | `WORKFLOWHUB_WORKSPACE_ROOT` | Workspace root directory |
| `--snakefile` | `WORKFLOWHUB_SNAKEFILE` | Path to AmpliconFlow `Snakefile` |
| `--workflow-config` | `WORKFLOWHUB_WORKFLOW_CONFIG` | Path to workflow default `config.yaml` |
| `--input-dir` | `WORKFLOWHUB_INPUT_DIR` | Base input directory |
| `--fastq-dir` | `WORKFLOWHUB_FASTQ_DIR` | FASTQ directory |
| `--ref-dir` | `WORKFLOWHUB_REF_DIR` | Reference FASTA directory |
| `--bed-dir` | `WORKFLOWHUB_BED_DIR` | Target BED directory |
| `--respro-dir` | `WORKFLOWHUB_RESPRO_DIR` | ResPro databases directory |
| `--sample-sheets-dir` | `WORKFLOWHUB_SAMPLE_SHEETS_DIR` | Sample sheets directory |
| `--config-file` | `WORKFLOWHUB_CONFIG_FILE` | Active `config.yaml` path |
| `--results-dir` | `WORKFLOWHUB_RESULTS_DIR` | Pipeline results output directory |
| `--max-cores` | `WORKFLOWHUB_MAX_CORES` | Maximum CPU cores exposed in the UI |
| `--snakemake-env` | `WORKFLOWHUB_SNAKEMAKE_ENV` | Conda environment for Snakemake execution |
| `--project-config` | `WORKFLOWHUB_PROJECT_CONFIG` | YAML file specifying any of the above keys |
| *(env only)* | `WORKFLOWHUB_UI_CONDA_ENV` | Conda environment for running Streamlit (default: `hub_env`) |

</details>

### Keep Running in the Background (`systemd` / `tmux`)

To keep the Web UI running permanently in the background, run it inside `tmux` or configure a user-level systemd service (`~/.config/systemd/user/foxlab-workflowhub.service`):

```ini
[Unit]
Description=FoxLab WorkflowHub Streamlit UI
After=network.target

[Service]
Type=simple
WorkingDirectory=/path/to/workspace
ExecStart=/path/to/workspace/WorkflowHub/run_ui.sh 8501
Restart=on-failure
RestartSec=5

[Install]
WantedBy=default.target
```

Then enable and start it:

```bash
systemctl --user daemon-reload
systemctl --user enable --now foxlab-workflowhub.service
```

---

## 3. Connect from a Workstation (SSH Port Forwarding)

From a user's Windows, macOS, or Linux workstation:

```bash
ssh -N -L 8501:127.0.0.1:8501 <user>@<server-hostname>
```

Then open **http://localhost:8501** in any browser.

> **Security note:** This app has no built-in authentication and can edit `config.yaml` and launch Snakemake workflows as the service user. It is designed strictly for `127.0.0.1` + SSH port forwarding on trusted hosts—do **not** bind to `0.0.0.0` or expose it directly on a public or untrusted multi-user network.

---

## 4. Documentation & Styling

- Architecture, Streamlit state flow, detached execution, and static report serving: see [`docs/architecture.md`](docs/architecture.md).
- Custom UI styling and brand assets live in [`styles/main.css`](styles/main.css) and [`styles/icons/`](styles/icons/) alongside the theme settings in [`.streamlit/config.toml`](.streamlit/config.toml).

## License

This project is licensed under the GNU General Public License v3.0 — see the [`LICENSE`](LICENSE) file for details.
