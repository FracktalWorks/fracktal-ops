# Sourced by the other scripts in this directory. Works around a Git Bash /
# Cloud SDK interaction on Windows: `gcloud` (the extension-less bash
# launcher on PATH) mis-resolves its own Python entrypoint path when
# MSYS_NO_PATHCONV=1 is set (crashes before running any command, something
# like "python.exe: can't open file 'C:\c\Users\...\gcloud.py'"), and
# `gcloud.cmd` (the batch launcher next to it) is a *worse* trap: it runs
# fine for simple calls, but Git Bash's invocation of any Windows batch file
# rebuilds the argument list into one command-line string for cmd.exe, and
# does it without reliably quoting arguments that contain spaces -- so any
# call with a human-readable value (`--display-name "GitHub Actions"`, an
# `--attribute-condition` with `&&`) fails with cmd.exe misparsing the
# command line, including the executable path itself (confirmed live,
# 2026-09-22: single-word arguments always worked, any argument containing a
# space always broke the same way).
#
# The reliable fix is to skip both launchers and call gcloud's own Python
# entrypoint directly, the same way gcloud.cmd's last line does internally
# (read from a real install: `"%CLOUDSDK_PYTHON%" -S "%CLOUDSDK_ROOT_DIR%\
# lib\gcloud.py" %*`) -- a native .exe invocation, which Git Bash passes
# argv to correctly with no intermediate cmd.exe re-parsing.
#
# No-op on Linux/Mac/CI: this only activates when a `gcloud.cmd` is found on
# PATH, which real Unix installs never have. There, gcloud is left alone.
if command -v gcloud.cmd >/dev/null 2>&1; then
  __gcloud_cmd_path="$(command -v gcloud.cmd)"
  __gcloud_sdk_root="$(cd "$(dirname "$__gcloud_cmd_path")/.." && { pwd -W 2>/dev/null || pwd; })"
  __gcloud_bundled_py="$__gcloud_sdk_root/platform/bundledpython/python.exe"
  if [ -f "$__gcloud_bundled_py" ]; then
    __gcloud_py_interp="$__gcloud_bundled_py"
  else
    __gcloud_py_interp="$(command -v python || command -v python3 || true)"
  fi
  __gcloud_entrypoint="$__gcloud_sdk_root/lib/gcloud.py"
  if [ -n "$__gcloud_py_interp" ] && [ -f "$__gcloud_entrypoint" ]; then
    gcloud() { PYTHONHOME= "$__gcloud_py_interp" -S "$__gcloud_entrypoint" "$@"; }
  fi
  # else: couldn't find a usable python or gcloud.py next to gcloud.cmd --
  # leave `gcloud` unshimmed and let it fail with its normal error, rather
  # than silently pretend this worked.
fi
