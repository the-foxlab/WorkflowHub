#!/usr/bin/env bash
set -euo pipefail

# Interactive, idempotent workspace installer for FoxLab WorkflowHub.
#
# Guides you through:
#   1. Choosing which external pipeline apps to install (all / some / none)
#   2. Creating separated Conda environments (hub_env + selected app envs)
#   3. Creating the standard workspace folder layout and seeding default configs
#
# Existing files, directories, symlinks, repositories, and Conda environments
# are never overwritten.
#
# Usage:
#   ./WorkflowHub/install.sh [TARGET_DIR]
#   ./WorkflowHub/install.sh --dir /path/to/workspace

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
TARGET_DIR="$(pwd)"
UI_ENV_NAME="${WORKFLOWHUB_UI_CONDA_ENV:-hub_env}"
UI_ENV_FILE="${SCRIPT_DIR}/hub_env.yaml"
WARNINGS=()

# Registry of external/installable apps.
# Add new external pipeline app keys here and define their metadata in the
# app_* helper functions below.
APP_KEYS=(
  "amplicon_flow"
)

app_label() {
  case "$1" in
    amplicon_flow) echo "AmpliconFlow" ;;
    *) echo "$1" ;;
  esac
}

app_description() {
  case "$1" in
    amplicon_flow) echo "Amplicon sequencing Snakemake pipeline (pipelines/AmpliconFlow)" ;;
    *) echo "" ;;
  esac
}

app_repo_url() {
  case "$1" in
    amplicon_flow) echo "${AMPLICONFLOW_REPO_URL:-https://github.com/the-foxlab/AmpliconFlow.git}" ;;
    *) echo "" ;;
  esac
}

app_rel_dir() {
  case "$1" in
    amplicon_flow) echo "pipelines/AmpliconFlow" ;;
    *) echo "" ;;
  esac
}

app_env_name() {
  case "$1" in
    amplicon_flow) echo "${WORKFLOWHUB_SNAKEMAKE_ENV:-ampliconflow_base}" ;;
    *) echo "" ;;
  esac
}

app_env_file() {
  local app_dir="${TARGET_DIR}/$(app_rel_dir "$1")"
  case "$1" in
    amplicon_flow)
      if [[ -f "${app_dir}/workflow/envs/base.yaml" ]]; then
        echo "${app_dir}/workflow/envs/base.yaml"
      elif [[ -f "${app_dir}/requirements/requirements_base_env.yaml" ]]; then
        echo "${app_dir}/requirements/requirements_base_env.yaml"
      else
        echo "${app_dir}/workflow/envs/base.yaml"
      fi
      ;;
    *) echo "" ;;
  esac
}

app_standard_dirs() {
  case "$1" in
    amplicon_flow)
      cat <<EOF
input/amplicon_flow/fastq_files
input/amplicon_flow/fasta_references
input/amplicon_flow/bed_files
input/amplicon_flow/respro_databases
input/amplicon_flow/sample_sheets
results/amplicon_flow
EOF
      ;;
  esac
}

app_seed_config() {
  case "$1" in
    amplicon_flow)
      local pipeline_dir="${TARGET_DIR}/$(app_rel_dir "$1")"
      local active_cfg="${TARGET_DIR}/input/amplicon_flow/config.yaml"
      local active_dir
      active_dir="$(dirname "${active_cfg}")"
      local default_cfg="${pipeline_dir}/config/config.yaml"
      if [[ ! -f "${default_cfg}" && -f "${pipeline_dir}/config.yaml" ]]; then
        default_cfg="${pipeline_dir}/config.yaml"
      fi

      if [[ -e "${active_cfg}" || -L "${active_cfg}" ]]; then
        echo "  [skip]   Active config exists (not overwritten): input/amplicon_flow/config.yaml"
      elif [[ ! -d "${active_dir}" ]]; then
        echo "  [skip]   Directory not present for config seed: input/amplicon_flow"
      elif [[ -f "${default_cfg}" ]]; then
        cp "${default_cfg}" "${active_cfg}"
        echo "  [create] Seeded initial config: input/amplicon_flow/config.yaml"
      else
        echo "  [info]   No default AmpliconFlow config.yaml found yet; skipping initial config seed"
      fi
      ;;
  esac
}

usage() {
  cat <<EOF
Usage: $(basename "$0") [OPTIONS] [TARGET_DIR]

Interactive, idempotent workspace installer for FoxLab WorkflowHub.
Prompts you to choose:
  1. Which external pipeline apps to install (all / some / none)
  2. Whether to create Conda environments (hub_env + selected apps)
  3. Whether to create standard workspace folders (pipelines/, input/, results/)

Never overwrites existing directories, files, symlinks, repositories, or Conda
environments.

Options:
  --dir PATH       Target workspace directory (default: current working dir)
  -h, --help       Show this help message

Optional environment overrides:
  WORKFLOWHUB_UI_CONDA_ENV   UI Conda environment name (default: ${UI_ENV_NAME})
  WORKFLOWHUB_SNAKEMAKE_ENV  AmpliconFlow Conda environment name (default: $(app_env_name amplicon_flow))
  AMPLICONFLOW_REPO_URL      Git repository URL for AmpliconFlow
                             (default: $(app_repo_url amplicon_flow))
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --dir)
      if [[ $# -lt 2 ]]; then
        echo "Error: --dir requires a path argument." >&2
        exit 1
      fi
      TARGET_DIR="$2"
      shift 2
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

normalize_lower() {
  printf '%s' "$1" | tr '[:upper:]' '[:lower:]' | sed 's/^[[:space:]]*//;s/[[:space:]]*$//'
}

detect_tools() {
  # Check common Conda installation locations if conda is not already in PATH
  if ! command -v conda >/dev/null 2>&1; then
    for cand in \
      "/opt/miniconda3/condabin" \
      "/opt/conda/condabin" \
      "${HOME}/miniconda3/condabin" \
      "${HOME}/miniforge3/condabin" \
      "${HOME}/anaconda3/condabin" \
      "${HOME}/mambaforge/condabin"
    do
      if [[ -x "${cand}/conda" ]]; then
        export PATH="${cand}:${PATH}"
        break
      fi
    done
  fi

  HAS_GIT=false
  GIT_BIN=""
  if GIT_BIN="$(command -v git 2>/dev/null)"; then
    HAS_GIT=true
  fi

  HAS_CONDA=false
  CONDA_BIN=""
  if CONDA_BIN="$(command -v conda 2>/dev/null)"; then
    HAS_CONDA=true
  fi
}

prompt_install_mode() {
  local reply=""
  local normalized=""
  while true; do
    printf "Install apps (all/some/none) [all]: "
    if ! IFS= read -r reply; then
      echo "" >&2
      echo "Error: unexpected end of input while reading app installation choice." >&2
      exit 1
    fi
    normalized="$(normalize_lower "${reply}")"
    case "${normalized}" in
      ""|all|a)
        INSTALL_MODE="all"
        return 0
        ;;
      some|s)
        INSTALL_MODE="some"
        return 0
        ;;
      none|n)
        INSTALL_MODE="none"
        return 0
        ;;
      *)
        echo "  Please answer 'all', 'some', or 'none'."
        ;;
    esac
  done
}

prompt_yes_no() {
  local prompt_text="$1"
  local default_choice="${2:-y}"
  local reply=""
  local normalized=""

  while true; do
    printf "%s [%s]: " "${prompt_text}" "${default_choice}"
    if ! IFS= read -r reply; then
      echo "" >&2
      echo "Error: unexpected end of input while waiting for (y/n) response." >&2
      exit 1
    fi
    normalized="$(normalize_lower "${reply}")"
    if [[ -z "${normalized}" ]]; then
      normalized="${default_choice}"
    fi
    case "${normalized}" in
      y|yes) return 0 ;;
      n|no)  return 1 ;;
      *)     echo "  Please answer 'y' or 'n'." ;;
    esac
  done
}

if [[ -e "${TARGET_DIR}" && ! -d "${TARGET_DIR}" ]]; then
  echo "Error: Target path exists and is not a directory: ${TARGET_DIR}" >&2
  exit 1
fi
mkdir -p "${TARGET_DIR}"
TARGET_DIR="$(cd "${TARGET_DIR}" && pwd)"

detect_tools

echo "==> FoxLab WorkflowHub Installer"
echo "    Target workspace: ${TARGET_DIR}"
echo ""
echo "Prerequisite check:"
if [[ "${HAS_GIT}" == true ]]; then
  echo "  [ok]     git found (${GIT_BIN})"
else
  echo "  [warn]   git not found in PATH!" >&2
  echo "           Cloning external pipeline repos requires git. Will continue and attempt other steps." >&2
fi
if [[ "${HAS_CONDA}" == true ]]; then
  echo "  [ok]     conda found (${CONDA_BIN})"
else
  echo "  [warn]   conda not found in PATH or standard Conda locations!" >&2
  echo "           Creating Conda environments requires Conda/Miniforge. Will continue and attempt other steps." >&2
fi
echo ""
echo "Built-in apps (always available in WorkflowHub UI):"
echo "  - Illumina Sample Sheet Generator"
echo "  - virHEAT (runs in ${UI_ENV_NAME})"
echo "  - ResistanceProfiler Online (external web portal)"
echo ""
echo "Installable pipeline apps:"
for key in "${APP_KEYS[@]}"; do
  echo "  - $(app_label "${key}"): $(app_description "${key}") [env: $(app_env_name "${key}")]"
done
echo ""

# Question 1: Which apps to install?
INSTALL_MODE="all"
prompt_install_mode

SELECTED_APPS=()
case "${INSTALL_MODE}" in
  all)
    SELECTED_APPS=("${APP_KEYS[@]}")
    ;;
  none)
    SELECTED_APPS=()
    ;;
  some)
    for key in "${APP_KEYS[@]}"; do
      if prompt_yes_no "  Install $(app_label "${key}")? (y/n)" "y"; then
        SELECTED_APPS+=("${key}")
      fi
    done
    ;;
esac

# Build display labels for selected apps and Conda environments
SELECTED_APP_LABELS=()
PLANNED_ENVS=("${UI_ENV_NAME}")
if [[ ${#SELECTED_APPS[@]} -gt 0 ]]; then
  for key in "${SELECTED_APPS[@]}"; do
    SELECTED_APP_LABELS+=("$(app_label "${key}")")
    env_name="$(app_env_name "${key}")"
    if [[ -n "${env_name}" ]]; then
      PLANNED_ENVS+=("${env_name}")
    fi
  done
fi

join_by() {
  local sep="$1"
  shift
  local first="$1"
  shift
  printf '%s' "${first}" "${@/#/${sep}}"
}

APPS_SUMMARY="none"
if [[ ${#SELECTED_APP_LABELS[@]} -gt 0 ]]; then
  APPS_SUMMARY="$(join_by ', ' "${SELECTED_APP_LABELS[@]}")"
fi
ENVS_SUMMARY="$(join_by ', ' "${PLANNED_ENVS[@]}")"

# Question 2: Create Conda environments?
CREATE_CONDA=false
if [[ ${#SELECTED_APPS[@]} -gt 0 ]]; then
  if prompt_yes_no "Create Conda envs for WorkflowHub and installed apps (${ENVS_SUMMARY})? (y/n)" "y"; then
    CREATE_CONDA=true
  fi
else
  if prompt_yes_no "Create Conda env for WorkflowHub UI (${UI_ENV_NAME})? (y/n)" "y"; then
    CREATE_CONDA=true
  fi
fi

# Question 3: Create standard folders?
CREATE_FOLDERS=false
if prompt_yes_no "Create standard folders? (y/n)" "y"; then
  CREATE_FOLDERS=true
fi

echo ""
echo "==> Installation summary"
echo "    Workspace:        ${TARGET_DIR}"
echo "    Install apps:     ${APPS_SUMMARY}"
if [[ "${CREATE_CONDA}" == true ]]; then
  echo "    Conda envs:       yes (${ENVS_SUMMARY})"
else
  echo "    Conda envs:       no"
fi
if [[ "${CREATE_FOLDERS}" == true ]]; then
  echo "    Standard folders: yes"
else
  echo "    Standard folders: no"
fi
echo ""

# 1. Create standard workspace directory structure (never overwrites existing dirs/files)
FOLDER_APPS=()
if [[ "${CREATE_FOLDERS}" == true ]]; then
  if [[ ${#SELECTED_APPS[@]} -gt 0 ]]; then
    FOLDER_APPS=("${SELECTED_APPS[@]}")
  else
    FOLDER_APPS=("${APP_KEYS[@]}")
  fi

  DIRS=("pipelines")
  for key in "${FOLDER_APPS[@]}"; do
    while IFS= read -r rel_dir; do
      [[ -n "${rel_dir}" ]] && DIRS+=("${rel_dir}")
    done < <(app_standard_dirs "${key}")
  done

  for rel in "${DIRS[@]}"; do
    dir_path="${TARGET_DIR}/${rel}"
    if [[ -d "${dir_path}" ]]; then
      echo "  [skip]   Directory exists (not overwritten): ${rel}"
    elif [[ -e "${dir_path}" || -L "${dir_path}" ]]; then
      echo "  [warn]   Path exists and is not a directory (not overwritten): ${rel}" >&2
      WARNINGS+=("Skipped folder '${rel}' because a non-directory path already exists there.")
    else
      mkdir -p "${dir_path}"
      echo "  [create] Directory: ${rel}"
    fi
  done
else
  echo "  [skip]   Standard workspace folders skipped"
fi

# 2. Clone selected external pipeline apps (never overwrites existing paths)
if [[ ${#SELECTED_APPS[@]} -eq 0 ]]; then
  echo "  [skip]   No external apps selected for installation"
else
  for key in "${SELECTED_APPS[@]}"; do
    label="$(app_label "${key}")"
    rel_dir="$(app_rel_dir "${key}")"
    repo_url="$(app_repo_url "${key}")"
    app_dir="${TARGET_DIR}/${rel_dir}"

    if [[ -e "${app_dir}" || -L "${app_dir}" ]]; then
      echo "  [skip]   ${label} already present (not overwritten): ${rel_dir}"
    elif [[ "${HAS_GIT}" != true ]]; then
      echo "  [warn]   'git' not found — cannot clone ${label} (${repo_url}); skipping." >&2
      WARNINGS+=("Could not clone ${label} because 'git' is not installed or not in PATH.")
    else
      mkdir -p "$(dirname "${app_dir}")"
      echo "  [clone]  Cloning ${label} (${repo_url}) -> ${rel_dir}"
      if ! git clone "${repo_url}" "${app_dir}"; then
        echo "  [warn]   Failed to clone ${label} from ${repo_url}; continuing with remaining steps." >&2
        WARNINGS+=("Cloning ${label} from ${repo_url} failed.")
      fi
    fi
  done
fi

# 3. Seed default config files when standard folders are enabled (never overwrites existing files)
if [[ "${CREATE_FOLDERS}" == true && ${#FOLDER_APPS[@]} -gt 0 ]]; then
  for key in "${FOLDER_APPS[@]}"; do
    app_seed_config "${key}"
  done
fi

# 4. Create separated Conda environments (never overwrites existing envs)
ensure_conda_env() {
  local env_name="$1"
  local env_file="$2"
  local label="$3"

  local env_exists=false
  for env_base in \
    "${HOME}/.conda/envs" \
    "/opt/miniconda3/envs" \
    "/opt/conda/envs" \
    "${HOME}/miniconda3/envs" \
    "${HOME}/miniforge3/envs" \
    "${HOME}/anaconda3/envs"
  do
    if [[ -d "${env_base}/${env_name}" ]]; then
      env_exists=true
      break
    fi
  done

  if [[ "${env_exists}" != true ]] && conda env list 2>/dev/null | awk '!/^#/ && NF {print $1}' | grep -Fxq "${env_name}"; then
    env_exists=true
  fi

  if [[ "${env_exists}" == true ]]; then
    echo "  [skip]   ${label} Conda environment '${env_name}' already exists (not overwritten)"
  elif [[ ! -f "${env_file}" ]]; then
    echo "  [info]   ${label} environment spec not found (skipping): ${env_file}"
  else
    echo "  [create] Creating ${label} Conda environment '${env_name}' from ${env_file}"
    if ! conda env create -n "${env_name}" -f "${env_file}"; then
      echo "  [warn]   Failed to create ${label} Conda environment '${env_name}'; continuing." >&2
      WARNINGS+=("Creating Conda environment '${env_name}' (${label}) failed.")
    fi
  fi
}

if [[ "${CREATE_CONDA}" == true ]]; then
  if [[ "${HAS_CONDA}" != true ]]; then
    echo "  [warn]   'conda' not found — cannot create Conda environments (${ENVS_SUMMARY}); skipping." >&2
    WARNINGS+=("Could not create Conda environments (${ENVS_SUMMARY}) because 'conda' is not installed or not in PATH.")
  else
    ensure_conda_env "${UI_ENV_NAME}" "${UI_ENV_FILE}" "WorkflowHub UI"

    if [[ ${#SELECTED_APPS[@]} -gt 0 ]]; then
      for key in "${SELECTED_APPS[@]}"; do
        env_name="$(app_env_name "${key}")"
        env_file="$(app_env_file "${key}")"
        label="$(app_label "${key}")"
        if [[ -n "${env_name}" ]]; then
          ensure_conda_env "${env_name}" "${env_file}" "${label}"
        fi
      done
    fi
  fi
else
  echo "  [skip]   Conda environment creation skipped"
fi

echo ""
if [[ ${#WARNINGS[@]} -gt 0 ]]; then
  echo "Setup finished with warnings:"
  for w in "${WARNINGS[@]}"; do
    echo "  - ${w}"
  done
  echo ""
  echo "You can safely re-run '${SCRIPT_DIR}/install.sh' after resolving the warnings above."
  echo "Existing folders, files, repositories, and Conda environments will not be overwritten."
else
  echo "Setup complete."
fi

echo ""
echo "Launch the Web UI with:"
echo "  ${SCRIPT_DIR}/run_ui.sh 8501"
if [[ "${CREATE_FOLDERS}" == false ]]; then
  echo ""
  echo "Note: Standard folders were not created. Pass custom paths to run_ui.sh"
  echo "(e.g. --snakefile, --input-dir, --results-dir, or --project-config) if needed."
fi
