#!/usr/bin/env bash
# Linux (Debian/Ubuntu) setup: apt packages, upstream installers for tools apt
# lacks or ships too old, then the shared steps in setup/lib.sh. Safe to re-run.
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"

[[ $(uname -s) == Linux ]] && have apt-get || die "setup/linux.sh expects Debian/Ubuntu (apt-get)"

# Where the user-level installers below put binaries; zsh/.zshrc and
# zsh/.zshenv put the same directories on PATH.
export PATH="$HOME/.local/bin:$HOME/.cargo/bin:$HOME/.atuin/bin:$HOME/.opencode/bin:$PATH"
mkdir -p "$HOME/.local/bin"

case "$(uname -m)" in
  x86_64) lazygit_arch=x86_64 tree_sitter_arch=x64 ;;
  aarch64 | arm64) lazygit_arch=arm64 tree_sitter_arch=arm64 ;;
  *) die "Unsupported architecture: $(uname -m)" ;;
esac

# "package" or "package:command". A package is skipped when dpkg already has it
# or its command is already on PATH (installed some other way).
APT_PACKAGES=(
  build-essential curl git unzip
  zsh stow tmux ripgrep:rg fd-find:fd fzf bat git-delta:delta zoxide
  gh glab kitty kitty-terminfo xclip xsel
  mosh p7zip-full:7z picocom tio ncdu
  # pyenv build dependencies
  libssl-dev zlib1g-dev libbz2-dev libreadline-dev libsqlite3-dev libncursesw5-dev
  xz-utils tk-dev libxml2-dev libxmlsec1-dev libffi-dev liblzma-dev
)

install_apt_packages() {
  log "apt packages"
  sudo apt-get update -qq
  local entry pkg cmd missing=()
  for entry in "${APT_PACKAGES[@]}"; do
    pkg=${entry%%:*}
    cmd=${entry#*:}
    if have "$cmd" || dpkg-query -W -f='${Status}' "$pkg" 2>/dev/null | grep -q "ok installed"; then
      continue
    fi
    if apt-cache show "$pkg" >/dev/null 2>&1; then
      missing+=("$pkg")
    else
      warn "apt has no package '$pkg' on this release; skipped"
    fi
  done
  if ((${#missing[@]})); then
    sudo apt-get install -y "${missing[@]}"
  else
    ok "all apt packages already installed"
  fi

  # Debian renames these binaries; configs and habits expect the upstream names.
  local pair from to
  for pair in fdfind:fd batcat:bat; do
    from=${pair%%:*}
    to=${pair#*:}
    if ! have "$to" && have "$from"; then
      ln -s "$(command -v "$from")" "$HOME/.local/bin/$to"
      ok "linked ~/.local/bin/$to -> $from"
    fi
  done
}

# Runs a shell snippet (an upstream installer) unless <command> is already on PATH.
install_if_missing() {
  local cmd=$1 script=$2
  if have "$cmd"; then
    ok "$cmd already installed"
  else
    echo "  installing $cmd"
    bash -o pipefail -c "$script"
  fi
}

install_neovim() {
  log "Neovim (LazyVim needs >= 0.11; apt's is older)"
  if have nvim; then
    local version
    version=$(nvim --version | sed -nE '1s/^NVIM v([0-9]+\.[0-9]+).*/\1/p')
    if [[ $(printf '0.11\n%s\n' "$version" | sort -V | head -1) == 0.11 ]]; then
      ok "nvim $version already installed"
    else
      warn "nvim $version is too old for LazyVim; remove it and re-run to get the snap"
    fi
  elif have snap; then
    sudo snap install nvim --classic
  else
    warn "snap not available; install Neovim >= 0.11 from https://github.com/neovim/neovim/releases"
  fi
}

install_node() {
  log "Node.js (Copilot and Mason tools in LazyVim)"
  if have node; then
    if (($(node -p 'process.versions.node.split(".")[0]') >= 20)); then
      ok "node $(node -v) already installed"
    else
      warn "node $(node -v) is older than 20; Copilot needs a newer one"
    fi
  else
    curl -fsSL https://deb.nodesource.com/setup_lts.x | sudo -E bash -
    sudo apt-get install -y nodejs
  fi
}

install_release_binaries() {
  log "lazygit and tree-sitter (GitHub releases; apt's are missing or too old)"
  local tmp
  if have lazygit; then
    ok "lazygit already installed"
  else
    local version
    version=$(curl -fsSL https://api.github.com/repos/jesseduffield/lazygit/releases/latest |
      sed -nE 's/.*"tag_name": *"v([^"]+)".*/\1/p')
    tmp=$(mktemp -d)
    curl -fsSL "https://github.com/jesseduffield/lazygit/releases/download/v${version}/lazygit_${version}_Linux_${lazygit_arch}.tar.gz" |
      tar -xz -C "$tmp" lazygit
    install -m 755 "$tmp/lazygit" "$HOME/.local/bin/lazygit"
    rm -rf "$tmp"
    ok "lazygit $version installed to ~/.local/bin"
  fi
  if have tree-sitter; then
    ok "tree-sitter already installed"
  else
    tmp=$(mktemp)
    curl -fsSL "https://github.com/tree-sitter/tree-sitter/releases/latest/download/tree-sitter-linux-${tree_sitter_arch}.gz" |
      gunzip >"$tmp"
    install -m 755 "$tmp" "$HOME/.local/bin/tree-sitter"
    rm -f "$tmp"
    ok "tree-sitter installed to ~/.local/bin"
  fi
}

install_upstream_tools() {
  log "Tools from upstream installers"
  # --no-modify-path and friends: PATH already comes from zsh/.zshrc and
  # zsh/.zshenv; otherwise these installers append to the tracked zsh files.
  install_if_missing cargo 'curl --proto "=https" --tlsv1.2 -sSf https://sh.rustup.rs | sh -s -- -y --no-modify-path'
  install_if_missing atuin 'curl --proto "=https" --tlsv1.2 -LsSf https://github.com/atuinsh/atuin/releases/latest/download/atuin-installer.sh | sh -s -- --no-modify-path'
  install_if_missing uv 'curl -LsSf https://astral.sh/uv/install.sh | env UV_NO_MODIFY_PATH=1 sh'
  install_if_missing opencode 'curl -fsSL https://opencode.ai/install | bash -s -- --no-modify-path'
  install_if_missing omp 'curl -fsSL https://omp.sh/install | sh'
  install_if_missing tailscale 'curl -fsSL https://tailscale.com/install.sh | sh'
  install_if_missing bun 'sudo npm install -g bun'
  if [[ -d $HOME/.pyenv ]]; then
    ok "pyenv already installed"
  else
    curl -fsSL https://pyenv.run | bash # includes pyenv-virtualenv
  fi
}

set_login_shell() {
  log "Login shell"
  local zsh_path current
  zsh_path=$(command -v zsh)
  current=$(getent passwd "$USER" | cut -d: -f7)
  if [[ $current == "$zsh_path" ]]; then
    ok "login shell is already zsh"
  elif chsh -s "$zsh_path"; then
    warn "Login shell changed to zsh; log out and back in for it to take effect"
  else
    warn "Could not change the login shell; run: chsh -s $zsh_path"
  fi
}

install_apt_packages
install_neovim
install_node
install_release_binaries
install_upstream_tools
link_dotfiles
install_oh_my_zsh
install_tmux_plugins
install_neovim_plugins
set_login_shell
finish
