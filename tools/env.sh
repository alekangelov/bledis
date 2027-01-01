# Source this before building: . tools/env.sh
# Puts the pinned Blood compiler, Clang and the reference Redis on PATH when they are
# installed under ~/.local. System-wide installs work without it.
[ -x "$HOME/.local/blood/blood" ] && PATH="$HOME/.local/blood:$PATH"
[ -x "$HOME/.local/redis-8.12.2/bin/redis-cli" ] && PATH="$HOME/.local/redis-8.12.2/bin:$PATH"
[ -x "$HOME/.local/clang-23/clang" ] && export BLOOD_CC="$HOME/.local/clang-23/clang"
export PATH
