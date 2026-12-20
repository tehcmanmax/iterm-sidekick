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
  setopt localoptions noglob
  local buf="${BUFFER:-}"
  local cmd=""
  # Trigger as soon as the user types "<command> " (word followed by space)
  if [[ "$buf" == *" "* ]]; then
    local trimmed="${buf#"${buf%%[![:space:]]*}"}"
    local -a words
    words=(${=trimmed})
    local idx=1
    # Skip leading sudo/env/nohup wrappers to show the real command
    while (( idx <= ${#words} )) && [[ "${words[$idx]}" == "sudo" || "${words[$idx]}" == "env" || "${words[$idx]}" == "nohup" ]]; do
      (( idx++ ))
    done
    if (( idx <= ${#words} )); then
      local base="${words[$idx]}"
      local rest="${trimmed#*"$base"}"
      if [[ "$rest" == [[:space:]]* ]]; then
        cmd="$base"
        if (( idx + 1 <= ${#words} )); then
          local sub="${words[$((idx + 1))]}"
          if [[ "$sub" != -* ]]; then
            cmd="$base $sub"
          fi
        fi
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
