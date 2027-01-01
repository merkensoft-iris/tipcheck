#!/usr/bin/env bash
# Stage the Python sidecar under build/sidecar/, which electron-builder ships as resources/sidecar/.
# Two packaged launch modes (src/main/sidecar/launch.ts tries them in this order):
#
#   embedded     build/sidecar/app/       the sidecar and its libraries as sources, plus packaging/main.py
#                build/sidecar/python/    a relocatable CPython 3.12 you supply in TIPCHECK_EMBED_PYTHON:
#                                         python-build-standalone's install/ on macOS and Linux
#                                         (bin/python3), the embeddable zip unpacked on Windows (python.exe)
#   pyinstaller  build/sidecar/tipcheck-sidecar/   a PyInstaller --onedir build (needs `pip install
#                                         pyinstaller` in TIPCHECK_PYTHON); --onedir because it starts
#                                         without unpacking itself first, as --onefile must
#
# Both are standard library only, so either stays small. Build on the platform you are packaging for.
set -euo pipefail

app_dir=$(cd "$(dirname "$0")/.." && pwd)
repo=$(cd "$app_dir/../.." && pwd)
out="$app_dir/build/sidecar"
python=${TIPCHECK_PYTHON:-python3}

stage_sources() {
  mkdir -p "$1"
  cp -R "$repo/sidecar/src/tipchecksidecar" "$repo/libraries/tipcheckstore/src/tipcheckstore" \
    "$repo/libraries/upstoxday/src/upstoxday" "$repo/libraries/tipcheckrecompute/src/tipcheckrecompute" \
    "$repo/libraries/tipcheckxbrl/src/tipcheckxbrl" "$repo/libraries/nsebhavcopy/src/nsebhavcopy" \
    "$repo/libraries/tipcheckmarket/src/tipcheckmarket" "$repo/libraries/tipcheckchecks/src/tipcheckchecks" "$1/"
  cp "$repo/sidecar/packaging/main.py" "$1/main.py"
  find "$1" -name __pycache__ -prune -exec rm -rf {} +
}

case "${1:-}" in
  embedded)
    embed=${TIPCHECK_EMBED_PYTHON:?set TIPCHECK_EMBED_PYTHON to a relocatable CPython 3.12 directory}
    rm -rf "$out"
    stage_sources "$out/app"
    cp -R "$embed" "$out/python"
    ;;
  pyinstaller)
    rm -rf "$out"
    work=$(mktemp -d)
    trap 'rm -rf "$work"' EXIT
    stage_sources "$work/app"
    "$python" -m PyInstaller --noconfirm --clean --onedir --name tipcheck-sidecar \
      --distpath "$out" --workpath "$work/build" --specpath "$work" \
      --paths "$work/app" --hidden-import tipchecksidecar.__main__ \
      --collect-submodules tipcheckchecks.checks \
      --add-data "$work/app/tipcheckstore/schema.sql:tipcheckstore" \
      --add-data "$work/app/tipcheckstore/evidence-dec-2026.json:tipcheckstore" \
      "$work/app/main.py"
    ;;
  *)
    echo "usage: $0 embedded|pyinstaller" >&2
    exit 2
    ;;
esac
echo "staged $1 sidecar in $out"
