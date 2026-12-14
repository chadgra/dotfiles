# Shared helpers and steps for setup/macos.sh and setup/linux.sh (sourced, not run).
# Every step checks what is already there first, so re-running is safe.
# Keep this bash 3.2 compatible: it is what /usr/bin/env bash finds on a fresh Mac.

DOTFILES_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
SETUP_DIR="$DOTFILES_DIR/setup"
CONFIG_DIR="$HOME/.config" # matches --target in .stowrc
TMUX_PLUGIN_DIR="$CONFIG_DIR/tmux/plugins"
OH_MY_ZSH_DIR="$HOME/.oh-my-zsh" # matches $ZSH in zsh/.zshrc
BACKUP_DIR="$HOME/.dotfiles-backup/$(date +%Y%m%d-%H%M%S)"
WARNINGS=()

log() { printf '\n\033[1;34m==> %s\033[0m\n' "$*"; }
ok() { printf '  \033[32m✓\033[0m %s\n' "$*"; }
warn() {
  printf '  \033[33m!\033[0m %s\n' "$*" >&2
  WARNINGS+=("$*")
}
die() {
  printf '\033[31m✗ %s\033[0m\n' "$*" >&2
  exit 1
}
have() { command -v "$1" >/dev/null 2>&1; }

clone_if_missing() {
  local url=$1 dest=$2
  if [[ -d $dest/.git ]]; then
    ok "$(basename "$dest") already present"
  else
    git clone --depth=1 "$url" "$dest"
  fi
}

# Move a path into $BACKUP_DIR, keeping its location relative to $HOME.
backup() {
  local path=$1
  local rel=${path#"$HOME"/}
  mkdir -p "$(dirname "$BACKUP_DIR/$rel")"
  mv "$path" "$BACKUP_DIR/$rel"
  warn "Moved existing $path to $BACKUP_DIR/$rel"
}

link_dotfiles() {
  log "Linking configs into $CONFIG_DIR (stow)"
  mkdir -p "$CONFIG_DIR"
  cd "$DOTFILES_DIR"

  # stow refuses to replace files it does not own (e.g. a kitty.conf the app
  # wrote on first launch). Move each conflicting top-level entry aside first.
  local report top
  if ! report=$(stow --no --restow . 2>&1); then
    while IFS= read -r top; do
      if [[ -e $CONFIG_DIR/$top || -L $CONFIG_DIR/$top ]]; then
        backup "$CONFIG_DIR/$top"
      fi
    done < <(sed -nE \
      -e 's/.* over existing target ([^ ]+) since .*/\1/p' \
      -e 's/.*existing target is [^:]*: (.+)$/\1/p' <<<"$report" | cut -d/ -f1 | sort -u)
  fi
  stow --restow .
  # setup.sh used to be stowed too; .stowrc ignores it now, so stow won't remove the old link.
  if [[ $(readlink "$CONFIG_DIR/setup.sh" 2>/dev/null) == */setup.sh ]]; then
    rm "$CONFIG_DIR/setup.sh"
  fi
  ok "configs linked"

  # zsh only reads ~/.zshenv; it points ZDOTDIR at ~/.config/zsh for the rest.
  local zshenv_target="$CONFIG_DIR/zsh/.zshenv_root"
  if [[ $(readlink "$HOME/.zshenv" 2>/dev/null) == "$zshenv_target" ]]; then
    ok "~/.zshenv already linked"
  else
    if [[ -e $HOME/.zshenv || -L $HOME/.zshenv ]]; then
      backup "$HOME/.zshenv"
    fi
    ln -s "$zshenv_target" "$HOME/.zshenv"
    ok "linked ~/.zshenv -> $zshenv_target"
  fi
  if [[ -e $HOME/.zshrc ]]; then
    warn "~/.zshrc is ignored (zsh reads ~/.config/zsh/.zshrc); move anything you need out of it"
  fi
}

install_oh_my_zsh() {
  log "oh-my-zsh"
  if [[ -d $OH_MY_ZSH_DIR ]]; then
    ok "oh-my-zsh already installed"
  else
    # ZDOTDIR + KEEP_ZSHRC: leave the repo's .zshrc alone instead of replacing it
    # with the template. CHSH/RUNZSH: don't switch shells in the middle of setup.
    curl -fsSL https://raw.githubusercontent.com/ohmyzsh/ohmyzsh/master/tools/install.sh |
      ZSH="$OH_MY_ZSH_DIR" ZDOTDIR="$CONFIG_DIR/zsh" KEEP_ZSHRC=yes CHSH=no RUNZSH=no sh -s -- --unattended
  fi
  # Third-party plugins listed in plugins=(...) in zsh/.zshrc.
  local plugin_dir="$OH_MY_ZSH_DIR/custom/plugins"
  clone_if_missing https://github.com/zsh-users/zsh-autosuggestions "$plugin_dir/zsh-autosuggestions"
  clone_if_missing https://github.com/zsh-users/zsh-syntax-highlighting "$plugin_dir/zsh-syntax-highlighting"
}

# Needs tmux, fzf and cargo installed and the configs linked.
install_tmux_plugins() {
  log "tmux plugins (TPM)"
  # TPM puts plugins next to an XDG tmux.conf, i.e. in ~/.config/tmux/plugins
  # (gitignored in this repo); tmux.conf loads tpm from there too.
  clone_if_missing https://github.com/tmux-plugins/tpm "$TMUX_PLUGIN_DIR/tpm"

  # TPM asks a tmux server that has loaded tmux.conf for its plugin list and
  # path, so keep a throwaway detached session alive while installing.
  local session=dotfiles-setup
  tmux new-session -d -s "$session" 2>/dev/null || true
  if "$TMUX_PLUGIN_DIR/tpm/bin/install_plugins"; then
    ok "tmux plugins installed"
  else
    warn "TPM could not install every plugin; start tmux and press <prefix> I"
  fi
  tmux kill-session -t "$session" 2>/dev/null || true

  # tmux-thumbs otherwise opens an interactive build prompt the first time it is used.
  local thumbs="$TMUX_PLUGIN_DIR/tmux-thumbs"
  if [[ ! -d $thumbs || -x $thumbs/target/release/thumbs ]]; then
    ok "tmux-thumbs binary already built"
  elif have cargo; then
    echo "  building tmux-thumbs with cargo"
    (cd "$thumbs" && RUSTFLAGS=-Awarnings cargo build --quiet --release --target-dir=target) ||
      warn "tmux-thumbs build failed; it will offer to build itself on first use"
  else
    warn "cargo not found; tmux-thumbs will offer to build or download itself on first use"
  fi
}

# Needs nvim, git, node, a C compiler and tree-sitter installed and the configs linked.
install_neovim_plugins() {
  log "Neovim plugins (lazy.nvim)"
  if ! have nvim; then
    warn "nvim not found; skipping plugin install"
  elif nvim --headless "+Lazy! install" +qa; then
    ok "plugins installed (Treesitter parsers and Mason tools finish on first launch)"
  else
    warn "lazy.nvim install failed; open nvim and run :Lazy install"
  fi
}

finish() {
  log "Done"
  if ((${#WARNINGS[@]})); then
    printf '\nNeeds attention:\n'
    printf '  - %s\n' "${WARNINGS[@]}"
  fi
  printf '\nNext: the manual steps in %s/README.md ("After the script").\n' "$DOTFILES_DIR"
}
