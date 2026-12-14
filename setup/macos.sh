#!/usr/bin/env bash
# macOS setup: Homebrew, the packages in setup/Brewfile, background services,
# then the shared steps in setup/lib.sh. Safe to re-run.
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"

[[ $(uname -s) == Darwin ]] || die "setup/macos.sh is for macOS; use setup/linux.sh"

log "Homebrew"
brew_bin=""
for candidate in /opt/homebrew/bin/brew /usr/local/bin/brew; do
  if [[ -x $candidate ]]; then
    brew_bin=$candidate
    break
  fi
done
if [[ -n $brew_bin ]]; then
  ok "Homebrew already installed"
else
  # Also installs the Xcode Command Line Tools (git, a C compiler). Needs an admin account.
  /bin/bash -c "$(curl -fsSL https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh)"
  brew_bin=/opt/homebrew/bin/brew
  [[ -x $brew_bin ]] || brew_bin=/usr/local/bin/brew
fi
eval "$("$brew_bin" shellenv)"

log "Homebrew packages (setup/Brewfile)"
# --no-upgrade: leave already-installed packages at their current version.
if ! brew bundle install --no-upgrade --file="$SETUP_DIR/Brewfile"; then
  warn "Some Brewfile entries failed (see above). Usually an app already installed outside Homebrew; remove it from /Applications and re-run, or ignore it."
fi

log "Background services"
if ! have atuin; then
  warn "atuin missing; skipped starting its daemon"
elif brew services list | awk '$1 == "atuin" && $2 == "started" { found = 1 } END { exit !found }'; then
  ok "atuin daemon already running"
else
  brew services start atuin || warn "Could not start the atuin daemon (brew services start atuin)"
fi
if ! have tailscale; then
  warn "tailscale missing; skipped starting tailscaled"
elif pgrep -qx tailscaled; then
  ok "tailscaled already running"
else
  echo "  tailscaled runs as root; sudo may ask for your password"
  sudo brew services start tailscale || warn "Could not start tailscaled (sudo brew services start tailscale)"
fi

link_dotfiles
install_oh_my_zsh
install_tmux_plugins
install_neovim_plugins
finish
