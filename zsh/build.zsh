# Build-box shortcuts (macOS only). A Mac that allows Remote Login sets
# BUILD_REV_PORT in .zsh_sensitive_values to get a reverse tunnel.

alias b='mosh -p 60000:60010 build-mosh -- tmux new -A -s main'
alias bs='while true; do ssh build -t tmux new -A -s main && break; sleep 2; done'
alias bunmount='diskutil unmount force ~/linux'

bmount() {
    local ssh_cmd=ssh
    [[ -n $BUILD_REV_PORT ]] && ssh_cmd="ssh -R ${BUILD_REV_PORT}:localhost:22"
    sshfs build: ~/linux -o reconnect,ServerAliveInterval=15,ServerAliveCountMax=3,volname=linux -o ssh_command="$ssh_cmd"
}
