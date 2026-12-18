# iterm-sidekick ZSH integration
# Emits iTerm2 user variables for current directory and live typed command.

[[ -n "${ITERM_SESSION_ID:-}" ]] || return 0

typeset -g _SIDEKICK_LAST_CMD=""
typeset -g _SIDEKICK_LAST_CWD=""

_sidekick_set_var() {
  local name="$1"
  local value="$2"
  local encoded
  encoded=$(printf '%s' "$value" | /usr/bin/base64 | tr -d '\n')
  printf '\033]1337;SetUserVar=%s=%s\007' "$name" "$encoded"
}

_sidekick_sync_cwd() {
  if [[ "$PWD" != "$_SIDEKICK_LAST_CWD" ]]; then
    _SIDEKICK_LAST_CWD="$PWD"
    _sidekick_set_var "sidekick_cwd" "$PWD"
  fi
}

_sidekick_clear_cmd() {
  if [[ -n "$_SIDEKICK_LAST_CMD" ]]; then
    _SIDEKICK_LAST_CMD=""
    _sidekick_set_var "sidekick_cmd" ""
  fi
}

_sidekick_precmd() {
  _sidekick_sync_cwd
  _sidekick_clear_cmd
}

_sidekick_chpwd() {
  _sidekick_sync_cwd
}

_sidekick_zle_redraw() {
  local buf="${BUFFER:-}"
  local cmd=""
  # Trigger as soon as the user types "<command> " (word followed by space)
  if [[ "$buf" == *" "* ]]; then
    cmd="${buf%% *}"
    # Skip leading sudo/env/nohup wrappers to show the real command
    if [[ "$cmd" == "sudo" || "$cmd" == "env" || "$cmd" == "nohup" ]]; then
      local rest="${buf#* }"
      rest="${rest#"${rest%%[![:space:]]*}"}"
      if [[ "$rest" == *" "* ]]; then
        cmd="${rest%% *}"
      else
        cmd=""
      fi
    fi
  fi
  if [[ "$cmd" != "$_SIDEKICK_LAST_CMD" ]]; then
    _SIDEKICK_LAST_CMD="$cmd"
    _sidekick_set_var "sidekick_cmd" "$cmd"
  fi
}

autoload -Uz add-zsh-hook add-zle-hook-widget
add-zsh-hook precmd _sidekick_precmd
add-zsh-hook chpwd _sidekick_chpwd
add-zle-hook-widget zle-line-pre-redraw _sidekick_zle_redraw

# Emit initial cwd on shell startup
_sidekick_sync_cwd
