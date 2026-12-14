# Build-box shortcuts (macOS only). Each Mac sets BUILD_REV_PORT in
# .zsh_sensitive_values so the reverse tunnels don't collide.
: ${BUILD_REV_PORT:=2200}

alias b='mosh -p 60000:60010 build -- tmux new -A -s main'
alias bs='while true; do ssh build -t tmux new -A -s main && break; sleep 2; done'
alias bmount="sshfs build: ~/linux -o reconnect,ServerAliveInterval=15,ServerAliveCountMax=3,volname=linux -o ssh_command='ssh -R
${BUILD_REV_PORT}:localhost:22'"
alias bunmount='diskutil unmount force ~/linux'

