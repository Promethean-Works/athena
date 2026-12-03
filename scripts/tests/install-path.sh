#!/usr/bin/env bash
# Tests install.sh's macOS PATH setup (shell profile lines) without installing anything.
# Runs on any OS: it loads the installer's functions and points HOME at a temp folder.
#   bash scripts/tests/install-path.sh
# The profile lines are matched literally ($HOME must not expand), and DRY_RUN, BIN_DIR
# and BREW are read by the sourced installer functions.
# shellcheck disable=SC2016,SC2034
set -euo pipefail

here="$(cd "$(dirname "$0")" && pwd)"
work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT
# Everything but the last line (`main "$@"`), so only the functions load.
sed '$d' "$here/../install.sh" > "$work/lib.sh"
# shellcheck disable=SC1091
source "$work/lib.sh"

fail() { printf 'FAIL: %s\n--- profile:\n%s\n' "$1" "$(cat "$PROFILE" 2>/dev/null)" >&2; exit 1; }
count() { grep -cF "$1" "$PROFILE" || true; }

export HOME="$work/home" SHELL=/bin/zsh
unset ZDOTDIR || true
mkdir -p "$HOME"
PROFILE="$HOME/.zprofile"
DRY_RUN=0 BIN_DIR="$HOME/.local/bin" BREW=/opt/homebrew/bin/brew
printf 'export KEEP=1\n' > "$PROFILE"

setup_path_macos >/dev/null
[ "$(count 'eval "$(/opt/homebrew/bin/brew shellenv)"')" = 1 ] || fail "brew shellenv line not added once"
[ "$(count 'export PATH="$HOME/.local/bin:$PATH"')" = 1 ] || fail "athena PATH line not added once"

setup_path_macos >/dev/null
[ "$(count 'brew shellenv')" = 1 ] || fail "a second install added the brew line again"
[ "$(count '.local/bin')" = 1 ] || fail "a second install added the athena line again"

remove_path_macos >/dev/null
[ "$(count '.local/bin')" = 0 ] || fail "uninstall left the athena PATH line"
[ "$(count 'brew shellenv')" = 1 ] || fail "uninstall removed Homebrew's line (Homebrew stays installed)"
[ "$(count 'export KEEP=1')" = 1 ] || fail "uninstall touched the user's own lines"

# A profile that already sets up brew and ~/.local/bin is left alone.
printf 'eval "$(/usr/local/bin/brew shellenv)"\nexport PATH="$HOME/.local/bin:$PATH"\n' > "$PROFILE"
before="$(cat "$PROFILE")"
setup_path_macos >/dev/null
[ "$(cat "$PROFILE")" = "$before" ] || fail "changed a profile that already had both"
remove_path_macos >/dev/null
[ "$(cat "$PROFILE")" = "$before" ] || fail "uninstall removed a line the user wrote"

# bash uses ~/.bash_profile only when it exists: a new one would hide ~/.profile.
SHELL=/bin/bash
[ "$(shell_profile)" = "$HOME/.profile" ] || fail "bash without ~/.bash_profile should use ~/.profile"
touch "$HOME/.bash_profile"
[ "$(shell_profile)" = "$HOME/.bash_profile" ] || fail "bash with ~/.bash_profile should use it"
rm -f "$HOME/.bash_profile"

# A dry run writes nothing.
SHELL=/bin/zsh DRY_RUN=1
rm -f "$PROFILE"
setup_path_macos >/dev/null
[ ! -e "$PROFILE" ] || fail "dry run wrote the profile"

# Linux: an installed Homebrew goes on the PATH of the user who ran sudo.
SHELL=/bin/zsh DRY_RUN=0
linux_home="$work/linuxuser"
mkdir -p "$linux_home/.linuxbrew/bin"
printf '#!/bin/sh\n' > "$linux_home/.linuxbrew/bin/brew"
chmod +x "$linux_home/.linuxbrew/bin/brew"
getent() { printf 'bob:x:1000:1000::%s:/bin/bash\n' "$linux_home"; }
run() { :; }  # chown needs root; the call itself isn't what's tested
SUDO_USER=bob setup_path_linux >/dev/null
PROFILE="$linux_home/.profile"
[ "$(count "eval \"\$($linux_home/.linuxbrew/bin/brew shellenv)\"")" = 1 ] || fail "Linux: brew line not added to the sudo user's profile"
SUDO_USER=bob setup_path_linux >/dev/null
[ "$(count 'brew shellenv')" = 1 ] || fail "Linux: a second install added the brew line again"
# No sudo user (a root login): only a hint, no profile written.
rm -f "$PROFILE"
SUDO_USER="" setup_path_linux >/dev/null
[ ! -e "$PROFILE" ] || fail "Linux: wrote a profile without a sudo user"

echo "install-path: ok"
