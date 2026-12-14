#!/usr/bin/env bash
# Installs the tools these configs use and links the configs into ~/.config.
# Safe to re-run: anything already installed or linked is left alone.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")"

case "$(uname -s)" in
  Darwin) exec ./setup/macos.sh ;;
  Linux) exec ./setup/linux.sh ;;
  *) echo "Unsupported OS: $(uname -s)" >&2 && exit 1 ;;
esac
