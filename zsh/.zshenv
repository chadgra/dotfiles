# rustup installer creates this; absent when rust comes from Homebrew
[[ -f "$HOME/.cargo/env" ]] && . "$HOME/.cargo/env"

# opencode
export PATH=$HOME/.opencode/bin:$PATH

export MOSH_SERVER_NETWORK_TMOUT=86400

# Zscaler re-signs TLS traffic; Bun/Node tools need the keychain CA store
[[ -d /Applications/Zscaler/Zscaler.app ]] && export NODE_USE_SYSTEM_CA=1

