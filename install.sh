#!/usr/bin/env bash
set -euo pipefail

# Idempotent workspace installer for FoxLab WorkflowHub & AmpliconFlow.
#
# Creates the expected directory structure in the current working directory
# (or an optional target directory), clones the AmpliconFlow Snakemake
# pipeline, seeds an initial config.yaml if absent, and creates both separated
# Conda environments:
#   1. Web UI environment (default: hub_env) from WorkflowHub/hub_env.yaml
#   2. AmpliconFlow Snakemake environment (default: ampliconflow_base) from
#      pipelines/AmpliconFlow/workflow/envs/base.yaml
#
# Existing files, directories, repositories, and Conda environments are never
# overwritten.
#
# Usage:
#   ./WorkflowHub/install.sh [TARGET_DIR]
#   ./WorkflowHub/install.sh --dir /path/to/workspace --repo-url https://...

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
TARGET_DIR="$(pwd)"
REPO_URL="${AMPLICONFLOW_REPO_URL:-https://github.com/the-foxlab/AmpliconFlow.git}"
UI_ENV_NAME="${CVG_UI_CONDA_ENV:-hub_env}"
SNAKEMAKE_ENV_NAME="${CVG_SNAKEMAKE_ENV:-ampliconflow_base}"
UI_ENV_FILE="${SCRIPT_DIR}/hub_env.yaml"
SKIP_CLONE=false
SKIP_CONDA=false

usage() {
  cat <<EOF
Usage: $(basename "$0") [OPTIONS] [TARGET_DIR]

Set up the FoxLab WorkflowHub workspace structure in TARGET_DIR (default: current
working directory), clone the AmpliconFlow pipeline, and create the separated
UI and Snakemake Conda environments. Never overwrites existing directories,
files, repositories, or environments.

Options:
  --dir PATH              Target workspace directory (default: current working dir)
  --repo-url URL          Git repository URL for AmpliconFlow
                          (default: ${REPO_URL})
  --ui-env NAME           UI Conda environment name (default: ${UI_ENV_NAME})
  --env-name NAME         Alias for --ui-env
  --snakemake-env NAME    AmpliconFlow Snakemake Conda env (default: ${SNAKEMAKE_ENV_NAME})
  --skip-clone            Skip git cloning AmpliconFlow
  --skip-conda            Skip Conda environment creation
  -h, --help              Show this help message
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --dir)
      TARGET_DIR="$2"
      shift 2
      ;;
    --repo-url)
      REPO_URL="$2"
      shift 2
      ;;
    --ui-env|--env-name)
      UI_ENV_NAME="$2"
      shift 2
      ;;
    --snakemake-env)
      SNAKEMAKE_ENV_NAME="$2"
      shift 2
      ;;
    --skip-clone)
      SKIP_CLONE=true
      shift
      ;;
    --skip-conda)
      SKIP_CONDA=true
      shift
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    -*)
      echo "Unknown option: $1" >&2
      usage >&2
      exit 1
      ;;
    *)
      TARGET_DIR="$1"
      shift
      ;;
  esac
done

mkdir -p "${TARGET_DIR}"
TARGET_DIR="$(cd "${TARGET_DIR}" && pwd)"

echo "==> Installing FoxLab WorkflowHub workspace in: ${TARGET_DIR}"

# 1. Create workspace directory structure (no overwrite)
DIRS=(
  "pipelines"
  "input/amplicon_flow/fastq_files"
  "input/amplicon_flow/fasta_references"
  "input/amplicon_flow/bed_files"
  "input/amplicon_flow/respro_databases"
  "input/amplicon_flow/sample_sheets"
  "results/amplicon_flow"
)

for rel in "${DIRS[@]}"; do
  dir_path="${TARGET_DIR}/${rel}"
  if [[ -d "${dir_path}" ]]; then
    echo "  [skip]   Directory exists: ${rel}"
  else
    mkdir -p "${dir_path}"
    echo "  [create] Directory: ${rel}"
  fi
done

# 2. Clone AmpliconFlow pipeline (no overwrite)
PIPELINE_DIR="${TARGET_DIR}/pipelines/AmpliconFlow"
if [[ "${SKIP_CLONE}" == true ]]; then
  echo "  [skip]   Pipeline clone skipped (--skip-clone)"
elif [[ -e "${PIPELINE_DIR}" ]]; then
  echo "  [skip]   Pipeline already present (not overwritten): pipelines/AmpliconFlow"
else
  if ! command -v git >/dev/null 2>&1; then
    echo "Error: 'git' is required to clone ${REPO_URL}" >&2
    exit 1
  fi
  echo "  [clone]  Cloning ${REPO_URL} -> pipelines/AmpliconFlow"
  git clone "${REPO_URL}" "${PIPELINE_DIR}"
fi

# 3. Seed active config.yaml from workflow default if not already present (no overwrite)
ACTIVE_CFG="${TARGET_DIR}/input/amplicon_flow/config.yaml"
DEFAULT_CFG="${PIPELINE_DIR}/config/config.yaml"
if [[ ! -f "${DEFAULT_CFG}" && -f "${PIPELINE_DIR}/config.yaml" ]]; then
  DEFAULT_CFG="${PIPELINE_DIR}/config.yaml"
fi
if [[ -f "${ACTIVE_CFG}" ]]; then
  echo "  [skip]   Active config exists (not overwritten): input/amplicon_flow/config.yaml"
elif [[ -f "${DEFAULT_CFG}" ]]; then
  cp -n "${DEFAULT_CFG}" "${ACTIVE_CFG}"
  echo "  [create] Seeded initial config: input/amplicon_flow/config.yaml"
else
  echo "  [info]   No default workflow config.yaml found yet; skipping initial config seed"
fi

# 4. Create separated Conda environments (no overwrite)
ensure_conda_env() {
  local env_name="$1"
  local env_file="$2"
  local label="$3"

  local env_exists=false
  if [[ -d "${HOME}/.conda/envs/${env_name}" ]]; then
    env_exists=true
  elif conda env list 2>/dev/null | awk '!/^#/ && NF {print $1}' | grep -Fxq "${env_name}"; then
    env_exists=true
  fi

  if [[ "${env_exists}" == true ]]; then
    echo "  [skip]   ${label} Conda environment '${env_name}' already exists (not overwritten)"
  elif [[ ! -f "${env_file}" ]]; then
    echo "  [info]   ${label} environment spec not found (skipping): ${env_file}"
  else
    echo "  [create] Creating ${label} Conda environment '${env_name}' from ${env_file}"
    conda env create -n "${env_name}" -f "${env_file}"
  fi
}

if [[ "${SKIP_CONDA}" == true ]]; then
  echo "  [skip]   Conda setup skipped (--skip-conda)"
else
  if ! command -v conda >/dev/null 2>&1 && [[ -d "/opt/miniconda3/condabin" ]]; then
    export PATH="/opt/miniconda3/condabin:${PATH}"
  fi

  if ! command -v conda >/dev/null 2>&1; then
    echo "Error: 'conda' not found in PATH. Install Conda/Miniconda or re-run with --skip-conda." >&2
    exit 1
  fi

  SNAKEMAKE_ENV_FILE="${PIPELINE_DIR}/workflow/envs/base.yaml"
  if [[ ! -f "${SNAKEMAKE_ENV_FILE}" && -f "${PIPELINE_DIR}/requirements/requirements_base_env.yaml" ]]; then
    SNAKEMAKE_ENV_FILE="${PIPELINE_DIR}/requirements/requirements_base_env.yaml"
  fi

  ensure_conda_env "${UI_ENV_NAME}" "${UI_ENV_FILE}" "UI"
  ensure_conda_env \
    "${SNAKEMAKE_ENV_NAME}" \
    "${SNAKEMAKE_ENV_FILE}" \
    "AmpliconFlow Snakemake"
fi

echo ""
echo "Setup complete."
echo "Launch the UI with:"
echo "  ${SCRIPT_DIR}/run_ui.sh 8501"
