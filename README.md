# iterm-sidekick

An always-visible right split pane for iTerm2 and ZSH that shows context-aware commands for your current directory, live help as you type, and cheatsheets for interactive terminal programs.

## Install via Homebrew

```bash
brew tap tehcmanmax/tap
brew install iterm-sidekick
iterm-sidekick install
```

`iterm-sidekick install` starts a background macOS LaunchAgent automatically. Every iTerm2 window and tab opens with the right pane visible by default. Press `Ctrl+Opt+H` to close or reopen it.

## What it does

- **Auto split pane.** Every new iTerm2 tab and window opens a 30% helper pane on the right. Keyboard focus stays in your left pane. Closing the left pane closes its paired helper pane automatically
- **Independent scrolling.** Hover your mouse over the right pane and scroll without stealing keyboard focus from your active terminal
- **Toggle anytime.** Press `Cmd+Opt+H` to hide or show the right pane in the current tab
- **Directory context.** At the ZSH prompt, shows project-specific commands (`.git`, `package.json`, `Makefile`, `pyproject.toml`, `build.gradle`, `Cargo.toml`, `go.mod`, `Dockerfile`) on top and common shell commands below
- **Live typing cues.** Typing `<command> ` (word plus space, such as `git ` or `docker `) switches the right pane to that command's help. Clearing the line or running the command returns to the directory view
- **Interactive programs.** Entering an interactive program such as `vim`, `less`, `man`, `python3`, `htop`, or `ssh` immediately switches the right pane to that program's cheatsheet via iTerm2's `jobName` monitor

## Lookup order

1. Subcommand help when typing `<command> <subcommand>` (e.g. `ollama stop`, `gh pr`), resolved via `tldr` and `<command> <subcommand> --help`
2. Custom plain-text sheets in `~/.config/iterm-helper/sheets/<name>.txt` (or `.md`)
3. `tldr` (`tealdeer`, installed as a Homebrew dependency) plus any `Available Commands` sections parsed from `<command> --help`
4. Trimmed `<command> --help` output (for safe non-interactive commands)

## Customizing cheatsheets

Starter sheets for `vim`, `less`, `man`, `git`, `python3`, `htop`, and `ssh` are seeded into `~/.config/iterm-helper/sheets/`. Edit them or drop a new `<program>.txt` file there using this format:

```text
# Section Heading
command  Short description
```

## CLI commands

```bash
iterm-sidekick install      # Set up AutoLaunch script, ZSH hooks, and starter sheets
iterm-sidekick status       # Check iTerm2 API, AutoLaunch script, ZSH hook, and tldr
iterm-sidekick sheets       # List custom cheatsheets
iterm-sidekick render --cwd . --cmd git
iterm-sidekick uninstall    # Remove AutoLaunch script and ZSH hooks (keeps your sheets)
```

## License

MIT
