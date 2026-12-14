# dotfiles

My configs for zsh, tmux, Neovim (LazyVim), kitty, wezterm, git, lazygit and
opencode, shared between macOS and Linux (Debian/Ubuntu). [GNU Stow](https://www.gnu.org/software/stow/)
links each top-level directory into `~/.config` (see `.stowrc`).

`./setup.sh` installs the tools these configs use and links the configs. It
works out which OS it is on and runs `setup/macos.sh` (Homebrew, `setup/Brewfile`)
or `setup/linux.sh` (apt plus upstream installers). Re-running it is safe:
anything already installed or linked is left alone, so run it again after
pulling changes or adding a tool.

## New machine

Do these in order; each step needs the one before it.

### macOS

1. **Homebrew.** Needs an admin account; elevate first if your account isn't one.
   It also installs the Xcode Command Line Tools, which provide `git`:

   ```bash
   /bin/bash -c "$(curl -fsSL https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh)"
   ```

2. **Clone this repo** to `~/dotfiles`. HTTPS works before you have an SSH key:

   ```bash
   git clone https://github.com/chadgra/dotfiles.git ~/dotfiles
   ```

3. **Run the setup script.** It asks for your password once, to start
   `tailscaled` as root:

   ```bash
   ~/dotfiles/setup.sh
   ```

4. Do the manual steps in [After the script](#after-the-script).

### Linux (Debian/Ubuntu)

1. `sudo apt install git`, then clone as in step 2 above.
2. Run `~/dotfiles/setup.sh`. It uses `sudo` for apt, snap and NodeSource, and
   `chsh` asks for your password to make zsh your login shell.
3. Log out and back in so zsh becomes your login shell, then do
   [After the script](#after-the-script).

## What the script does

The steps run in this order because each one depends on the ones before it:

1. **Packages.** On macOS everything in `setup/Brewfile`. On Linux the apt
   packages listed in `setup/linux.sh`, plus these, because apt either doesn't
   have them or has versions too old for these configs: Neovim (snap), Node
   (NodeSource), lazygit and tree-sitter (GitHub releases), rust (rustup),
   atuin, uv, opencode, omp, tailscale, bun and pyenv (their own installers).
   On Linux it also links `fd` and `bat` to Debian's `fdfind` and `batcat`.
   A Linux package is skipped if its command is already on `PATH`, however it
   got there.
2. **Services (macOS only).** Starts the atuin daemon (`brew services`) and
   `tailscaled` (`sudo brew services`).
3. **Configs.** Runs `stow --restow .` into `~/.config`, and links
   `~/.zshenv` to `zsh/.zshenv_root`, which points zsh at `~/.config/zsh`.
   If something is already where a link needs to go (for example a
   `kitty.conf` the app wrote on first launch), it's moved to
   `~/.dotfiles-backup/<timestamp>/` first.
4. **oh-my-zsh**, installed without touching the repo's `.zshrc`, plus the
   `zsh-autosuggestions` and `zsh-syntax-highlighting` plugins.
5. **tmux plugins.** Clones TPM into `~/.config/tmux/plugins/tpm` and installs
   every `@plugin` in `tmux.conf`, so you don't need to press `<prefix> I` the
   first time. It also builds the tmux-thumbs binary with cargo; without that,
   tmux-thumbs opens an interactive build prompt the first time you use it.
   This needs fzf and rust from step 1.
6. **Neovim plugins.** Runs `nvim --headless "+Lazy! install"`. This needs
   git, node, a C compiler and tree-sitter from step 1.
7. **Login shell (Linux only):** `chsh` to zsh.

At the end it lists anything that needs your attention.

## After the script

These steps need a login, a GUI or a secret, so the script can't do them.

### Shell

- Open a new terminal (or `exec zsh`) so the new `.zshenv`, `.zprofile` and
  `.zshrc` load.
- Put API keys and other secrets in `~/.config/zsh/.zsh_sensitive_values`
  (gitignored). `.zshrc` sources it if it exists.

### SSH keys (GitHub and GitLab)

```bash
ssh-keygen -t ed25519 -C "<machine-name>" -f ~/.ssh/<machine-name>
```

macOS: create `~/.ssh/config` containing:

```
Host *
  AddKeysToAgent yes
  UseKeychain yes
  IdentityFile ~/.ssh/<machine-name>
```

Then run `ssh-add --apple-use-keychain ~/.ssh/<machine-name>`. Copy the
public key (`pbcopy < ~/.ssh/<machine-name>.pub`) into GitHub and GitLab, and
check it works with `ssh -T git@github.com` and `ssh -T git@gitlab.com`. Then
switch this repo to SSH so you can push:

```bash
git -C ~/dotfiles remote set-url origin git@github.com:chadgra/dotfiles.git
```

### tmux

The prefix is `Ctrl-b`.

- If tmux was **already running** when you ran setup, reload the config with
  `<prefix> R` (or `tmux source ~/.config/tmux/tmux.conf`), then install
  plugins with `<prefix> I`. A tmux started after setup needs neither.
- If the status bar has no catppuccin theme, or a plugin key does nothing,
  press `<prefix> I`. TPM prints what it installed.
- `<prefix> U` updates plugins.
- tmux-continuum restores your last saved sessions when tmux starts.

### Neovim

- The first launch finishes installing Treesitter parsers and Mason tools in
  the background. Give it a minute, then run `:checkhealth`.
- Run `:Copilot auth` to sign in to GitHub Copilot.

### atuin (shell history sync)

1. On a machine that's already synced, run `atuin key` and copy the key.
2. On the new machine, run `atuin login -u <username>` and paste the key when it asks.
3. Run `atuin import auto` to import existing shell history, then `atuin sync`.

### CLI logins

```bash
sudo tailscale up            # opens a browser to join the tailnet
gh auth login
glab auth login              # used by the opencode GitLab MR skills
opencode auth login
opencode mcp auth atlassian  # Jira/Confluence MCP in opencode.json
```

### Python

pyenv is installed, but no Python versions are. Install one and make it the default:

```bash
pyenv install 3.13
pyenv global 3.13
```

### macOS apps

- **kitty:** open it once and allow it through Gatekeeper. Its config and fonts
  are already in place.
- **Alfred:** open it, grant the permissions it asks for, and set its hotkey.

### Linux desktop

- To make kitty the default terminal: `echo kitty.desktop > ~/.config/xdg-terminals.list`.

## Day to day

- **Pulling changes:** run `./setup.sh` again. It picks up new links, packages
  and plugins and skips everything already in place.
- **Adding a tool:** add it to `setup/Brewfile` and to `APT_PACKAGES` (or an
  installer step) in `setup/linux.sh`.
- **Adding a config:** add a top-level directory named for its `~/.config`
  entry and re-run `./setup.sh`.

## Troubleshooting

- **"Some Brewfile entries failed":** usually a cask app that was installed
  outside Homebrew, for example dragged into `/Applications`. Delete the app and
  re-run, or ignore the message.
- **Something moved to `~/.dotfiles-backup/`:** a file was sitting where stow
  needed a link. Merge anything you want to keep into the repo copy.
- **`apt has no package '…'`:** your Ubuntu release doesn't ship that package.
  Install it another way, or ignore it.
- **git-delta:** git and lazygit use `delta` as their diff pager. If diffs come
  out raw, check `delta` is on `PATH`.
