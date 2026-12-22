"""iTerm2 Python API AutoLaunch daemon for iterm-sidekick."""

from __future__ import annotations

import asyncio
import os
import shlex
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path

from .lookup import (
    DEFAULT_SHEETS_DIR,
    INTERACTIVE_REMOTE_APPS,
    detect_remote_app_from_screen,
    extract_prompt_base_command,
    extract_typed_command_from_line,
    is_prompt_line,
    is_remote_shell_job,
    render_context,
)

RIGHT_PANE_FRACTION = 0.30
STATE_ROOT = Path(tempfile.gettempdir()) / "iterm-sidekick"


@dataclass
class PaneState:
    main_session_id: str
    helper_session_id: str | None = None
    state_file: Path = field(default_factory=lambda: STATE_ROOT / "default.txt")
    cwd: str = ""
    job_name: str = "zsh"
    typed_cmd: str = ""
    remote_typed_cmd: str = ""
    remote_active_app: str = ""
    remote_last_prompt_app: str = ""
    last_rendered: str = ""
    tasks: list[asyncio.Task] = field(default_factory=list)
    remote_screen_task: asyncio.Task | None = None


def _read_cursor_line_and_screen(contents: object) -> tuple[str, list[str]]:
    """Return (full_cursor_line, all_screen_lines) from an iTerm2 ScreenContents snapshot."""
    if contents is None:
        return "", []
    n_lines = getattr(contents, "number_of_lines", 0)
    coord = getattr(contents, "cursor_coord", None)
    if not n_lines:
        return "", []
    lines = [contents.line(i).string for i in range(n_lines)]
    if coord is None:
        return "", lines
    cursor_x = int(getattr(coord, "x", 0))
    cursor_y = int(getattr(coord, "y", 0))
    base_y = int(getattr(contents, "number_of_lines_above_screen", 0) or 0)

    if 0 <= cursor_y < n_lines:
        row_idx = cursor_y
    elif 0 <= cursor_y - base_y < n_lines:
        row_idx = cursor_y - base_y
    else:
        row_idx = -1
        for i in range(n_lines - 1, -1, -1):
            if lines[i].strip():
                row_idx = i
                break
        if row_idx < 0:
            return "", lines

    start_idx = row_idx
    while start_idx > 0:
        prev_line = contents.line(start_idx - 1)
        if getattr(prev_line, "hard_eol", True):
            break
        start_idx -= 1

    parts: list[str] = []
    for i in range(start_idx, row_idx + 1):
        text = lines[i]
        if i == row_idx and cursor_x > len(text):
            text = text + (" " * (cursor_x - len(text)))
        parts.append(text)
    return "".join(parts), lines


def _extract_command_from_screen(contents: object) -> str:
    """Extract the typed command from the cursor line of an iTerm2 ScreenContents snapshot."""
    cursor_line, _ = _read_cursor_line_and_screen(contents)
    return extract_typed_command_from_line(cursor_line)


def _inspect_remote_screen(
    contents: object, last_prompt_app: str = ""
) -> tuple[str, str, str]:
    """Return (remote_typed_cmd, remote_active_app, next_last_prompt_app) for an SSH screen."""
    cursor_line, lines = _read_cursor_line_and_screen(contents)
    if not lines:
        return "", "", last_prompt_app

    # Check screen signatures first so editing shell/markdown lines inside vim/htop stays detected
    detected_app = detect_remote_app_from_screen(lines, cursor_line)
    if detected_app:
        # Inside tmux, still show live typed-command help when typing at a shell prompt
        if detected_app == "tmux" and is_prompt_line(cursor_line):
            typed = extract_typed_command_from_line(cursor_line)
            base = extract_prompt_base_command(cursor_line)
            next_prompt_app = base if base in INTERACTIVE_REMOTE_APPS else "tmux"
            if typed:
                return typed, "", next_prompt_app
            return "", "tmux", next_prompt_app
        return "", detected_app, last_prompt_app

    # Back at a remote shell prompt: clear active app and track typed/submitted command
    if is_prompt_line(cursor_line):
        typed = extract_typed_command_from_line(cursor_line)
        base = extract_prompt_base_command(cursor_line)
        next_prompt_app = base if base in INTERACTIVE_REMOTE_APPS else ""
        return typed, "", next_prompt_app

    # Non-prompt screen with no explicit signature: keep recently launched interactive app if any
    if last_prompt_app:
        return "", last_prompt_app, last_prompt_app
    return "", "", ""


def _log(msg: str) -> None:
    ts = time.strftime("%Y-%m-%d %H:%M:%S")
    sys.stderr.write(f"[iterm-sidekick {ts}] {msg}\n")
    sys.stderr.flush()


def _viewer_command(state_file: Path) -> str:
    py = shlex.quote(sys.executable)
    pkg_parent = shlex.quote(str(Path(__file__).resolve().parent.parent))
    sf = shlex.quote(str(state_file))
    return f"PYTHONPATH={pkg_parent} exec {py} -m iterm_sidekick.cli viewer {sf}\n"


def _write_state(state: PaneState) -> None:
    STATE_ROOT.mkdir(parents=True, exist_ok=True)
    is_remote = is_remote_shell_job(state.job_name)
    active_typed_cmd = state.remote_typed_cmd if is_remote else state.typed_cmd
    active_remote_app = state.remote_active_app if is_remote else ""
    rendered = render_context(
        cwd=state.cwd or str(Path.home()),
        job_name=state.job_name,
        typed_cmd=active_typed_cmd,
        sheets_dir=DEFAULT_SHEETS_DIR,
        remote_app=active_remote_app,
    )
    if rendered == state.last_rendered:
        return
    state.last_rendered = rendered
    tmp = state.state_file.with_suffix(".tmp")
    tmp.write_text(rendered, encoding="utf-8")
    os.replace(tmp, state.state_file)


async def _resize_split(app, main_sid: str, helper_sid: str) -> None:
    import iterm2

    try:
        # Wait briefly so iTerm2 and window managers (like AeroSpace) finish layout
        await asyncio.sleep(0.2)
        await app.async_refresh()
        main_session = app.get_session_by_id(main_sid)
        helper_session = app.get_session_by_id(helper_sid)
        if main_session is None or helper_session is None:
            return
        main_size = main_session.grid_size
        helper_size = helper_session.grid_size
        total_cols = main_size.width + helper_size.width
        if total_cols < 40:
            return
        target_helper_cols = max(32, int(total_cols * RIGHT_PANE_FRACTION))
        target_main_cols = max(20, total_cols - target_helper_cols)
        main_session.preferred_size = iterm2.util.Size(target_main_cols, main_size.height)
        helper_session.preferred_size = iterm2.util.Size(target_helper_cols, helper_size.height)
        tab = main_session.tab
        if tab is not None:
            await tab.async_update_layout()
    except Exception:
        pass


def _iterm2_is_running() -> bool:
    res = subprocess.run(
        ["/usr/bin/pgrep", "-x", "iTerm2"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        check=False,
    )
    return res.returncode == 0


def run_daemon() -> None:
    """Entry point invoked by the LaunchAgent daemon. Reconnects whenever iTerm2 starts."""
    import iterm2

    STATE_ROOT.mkdir(parents=True, exist_ok=True)

    async def main(connection: iterm2.Connection) -> None:
        app = await iterm2.async_get_app(connection)
        pairs: dict[str, PaneState] = {}  # main_session_id -> PaneState
        helper_ids: set[str] = set()
        disabled_tabs: set[str] = set()

        async def attach_monitors(main_session: iterm2.Session, state: PaneState) -> None:
            sid = state.main_session_id

            async def watch_remote_screen() -> None:
                try:
                    while sid in pairs and is_remote_shell_job(state.job_name):
                        session = app.get_session_by_id(sid) or main_session
                        try:
                            contents = await asyncio.wait_for(
                                session.async_get_screen_contents(), timeout=2.0
                            )
                        except asyncio.TimeoutError:
                            contents = None
                        if contents is not None:
                            cmd, app_name, next_prompt_app = _inspect_remote_screen(
                                contents, state.remote_last_prompt_app
                            )
                            state.remote_last_prompt_app = next_prompt_app
                            if cmd != state.remote_typed_cmd or app_name != state.remote_active_app:
                                state.remote_typed_cmd = cmd
                                state.remote_active_app = app_name
                                _write_state(state)
                        await asyncio.sleep(0.15)
                except asyncio.CancelledError:
                    return
                except Exception as exc:
                    if "SESSION_NOT_FOUND" in str(exc):
                        return
                    _log(f"watch_remote_screen({sid}) error: {exc!r}")

            def sync_remote_watcher() -> None:
                if is_remote_shell_job(state.job_name):
                    if state.remote_screen_task is None or state.remote_screen_task.done():
                        state.remote_screen_task = asyncio.create_task(watch_remote_screen())
                elif state.remote_screen_task is not None:
                    state.remote_screen_task.cancel()
                    state.remote_screen_task = None
                    state.remote_typed_cmd = ""
                    state.remote_active_app = ""
                    state.remote_last_prompt_app = ""

            # Attach VariableMonitors for path, jobName, user.sidekick_cwd, user.sidekick_cmd
            async def watch_var(var_name: str, attr: str) -> None:
                try:
                    async with iterm2.VariableMonitor(
                        connection,
                        iterm2.VariableScopes.SESSION,
                        var_name,
                        sid,
                    ) as mon:
                        while sid in pairs:
                            val = await mon.async_get()
                            setattr(state, attr, "" if val is None else str(val))
                            if attr == "job_name":
                                sync_remote_watcher()
                            _write_state(state)
                except asyncio.CancelledError:
                    return
                except Exception as exc:
                    if "SESSION_NOT_FOUND" in str(exc):
                        return
                    _log(f"watch_var({sid}, {var_name}) error: {exc!r}")

            state.tasks = [
                asyncio.create_task(watch_var("path", "cwd")),
                asyncio.create_task(watch_var("user.sidekick_cwd", "cwd")),
                asyncio.create_task(watch_var("jobName", "job_name")),
                asyncio.create_task(watch_var("user.sidekick_cmd", "typed_cmd")),
            ]
            sync_remote_watcher()

        async def _build_state(main_session: iterm2.Session) -> PaneState:
            sid = main_session.session_id
            state_file = STATE_ROOT / f"pane-{sid}.txt"
            cwd = (
                await main_session.async_get_variable("user.sidekick_cwd")
                or await main_session.async_get_variable("path")
                or str(Path.home())
            )
            job = await main_session.async_get_variable("jobName") or "zsh"
            typed = await main_session.async_get_variable("user.sidekick_cmd") or ""
            return PaneState(
                main_session_id=sid,
                state_file=state_file,
                cwd=str(cwd),
                job_name=str(job),
                typed_cmd=str(typed),
            )

        async def reattach_existing_pair(
            main_session: iterm2.Session, helper_session: iterm2.Session
        ) -> None:
            sid = main_session.session_id
            if sid in helper_ids or sid in pairs:
                return
            state = await _build_state(main_session)
            state.helper_session_id = helper_session.session_id
            pairs[sid] = state
            helper_ids.add(helper_session.session_id)
            _write_state(state)
            await attach_monitors(main_session, state)

        async def open_helper_for(main_session: iterm2.Session) -> None:
            sid = main_session.session_id
            if sid in helper_ids or sid in pairs:
                return
            tab = main_session.tab
            if tab is not None and tab.tab_id in disabled_tabs:
                return

            state = await _build_state(main_session)
            pairs[sid] = state
            _write_state(state)

            try:
                helper = await asyncio.wait_for(
                    main_session.async_split_pane(vertical=True), timeout=5.0
                )
            except Exception as exc:
                _log(f"open_helper_for({sid}) split error: {exc!r}")
                pairs.pop(sid, None)
                return

            state.helper_session_id = helper.session_id
            helper_ids.add(helper.session_id)

            # Start variable and remote-screen monitors immediately so updates never stall
            await attach_monitors(main_session, state)

            try:
                await asyncio.wait_for(_resize_split(app, sid, helper.session_id), timeout=3.0)
            except Exception as exc:
                _log(f"open_helper_for({sid}) resize error: {exc!r}")
            try:
                await asyncio.wait_for(
                    helper.async_send_text(_viewer_command(state.state_file)), timeout=3.0
                )
            except Exception as exc:
                _log(f"open_helper_for({sid}) send_text error: {exc!r}")
            # Keep keyboard focus in the main left pane without stealing macOS window focus
            try:
                await asyncio.wait_for(
                    main_session.async_activate(select_tab=False, order_window_front=False),
                    timeout=3.0,
                )
            except Exception as exc:
                _log(f"open_helper_for({sid}) activate error: {exc!r}")

        async def close_helper_for(main_sid: str) -> None:
            state = pairs.pop(main_sid, None)
            if state is None:
                return
            if state.remote_screen_task is not None:
                state.remote_screen_task.cancel()
                state.remote_screen_task = None
            for task in state.tasks:
                task.cancel()
            if state.helper_session_id:
                helper_ids.discard(state.helper_session_id)
                helper = app.get_session_by_id(state.helper_session_id)
                if helper is not None:
                    try:
                        await helper.async_close(force=True)
                    except Exception:
                        pass
            try:
                state.state_file.unlink(missing_ok=True)
            except OSError:
                pass

        async def toggle_current_tab() -> None:
            window = app.current_terminal_window
            if window is None or window.current_tab is None:
                return
            tab = window.current_tab
            session = tab.current_session
            if session is None:
                return
            # Find the main session in this tab
            main_sid = None
            for s in tab.sessions:
                if s.session_id in pairs:
                    main_sid = s.session_id
                    break
            if main_sid is not None:
                disabled_tabs.add(tab.tab_id)
                await close_helper_for(main_sid)
            else:
                disabled_tabs.discard(tab.tab_id)
                target = session
                if target.session_id in helper_ids:
                    for s in tab.sessions:
                        if s.session_id not in helper_ids:
                            target = s
                            break
                await open_helper_for(target)

        # Attach to existing tabs on startup (single-pane tabs or already-split sidekick tabs)
        for window in app.terminal_windows:
            for tab in window.tabs:
                if len(tab.sessions) == 1:
                    await open_helper_for(tab.sessions[0])
                elif len(tab.sessions) == 2:
                    s0, s1 = tab.sessions[0], tab.sessions[1]
                    s0_has_state = (STATE_ROOT / f"pane-{s0.session_id}.txt").exists()
                    s1_has_state = (STATE_ROOT / f"pane-{s1.session_id}.txt").exists()
                    if s0_has_state and not s1_has_state:
                        await reattach_existing_pair(s0, s1)
                    elif s1_has_state and not s0_has_state:
                        await reattach_existing_pair(s1, s0)

        async def monitor_new_sessions() -> None:
            async with iterm2.NewSessionMonitor(connection) as mon:
                while True:
                    session_id = await mon.async_get()
                    if session_id in helper_ids or session_id in pairs:
                        continue
                    session = app.get_session_by_id(session_id)
                    if session is None:
                        await asyncio.sleep(0.1)
                        await app.async_refresh()
                        session = app.get_session_by_id(session_id)
                    if session is None:
                        continue
                    # Only auto-split when a tab starts fresh (1 pane)
                    tab = session.tab
                    if tab is not None and len(tab.sessions) == 1:
                        asyncio.create_task(open_helper_for(session))

        async def monitor_terminations() -> None:
            async with iterm2.SessionTerminationMonitor(connection) as mon:
                while True:
                    session_id = await mon.async_get()
                    if session_id in pairs:
                        await close_helper_for(session_id)
                    elif session_id in helper_ids:
                        helper_ids.discard(session_id)
                        for m_sid, st in list(pairs.items()):
                            if st.helper_session_id == session_id:
                                st.helper_session_id = None
                                if st.remote_screen_task is not None:
                                    st.remote_screen_task.cancel()
                                    st.remote_screen_task = None
                                for task in st.tasks:
                                    task.cancel()
                                pairs.pop(m_sid, None)
                                break

        async def monitor_toggle_shortcut() -> None:
            # Intercept Ctrl+Opt+H (primary, avoids macOS Hide Others Cmd+Opt+H)
            # and Cmd+Opt+H (if Hide Others is remapped) to toggle the helper pane.
            p_ctrl_opt = iterm2.KeystrokePattern()
            p_ctrl_opt.required_modifiers = [iterm2.Modifier.CONTROL, iterm2.Modifier.OPTION]
            p_ctrl_opt.forbidden_modifiers = [iterm2.Modifier.COMMAND, iterm2.Modifier.SHIFT]
            p_ctrl_opt.characters_ignoring_modifiers = ["h", "H"]

            p_cmd_opt = iterm2.KeystrokePattern()
            p_cmd_opt.required_modifiers = [iterm2.Modifier.COMMAND, iterm2.Modifier.OPTION]
            p_cmd_opt.forbidden_modifiers = [iterm2.Modifier.CONTROL, iterm2.Modifier.SHIFT]
            p_cmd_opt.characters_ignoring_modifiers = ["h", "H"]

            async with iterm2.KeystrokeFilter(connection, [p_ctrl_opt, p_cmd_opt]):
                async with iterm2.KeystrokeMonitor(connection) as mon:
                    while True:
                        ks = await mon.async_get()
                        mods = set(ks.modifiers)
                        is_h = (ks.characters_ignoring_modifiers or "").lower() == "h"
                        is_ctrl_opt = (
                            iterm2.Modifier.CONTROL in mods
                            and iterm2.Modifier.OPTION in mods
                            and iterm2.Modifier.COMMAND not in mods
                            and iterm2.Modifier.SHIFT not in mods
                        )
                        is_cmd_opt = (
                            iterm2.Modifier.COMMAND in mods
                            and iterm2.Modifier.OPTION in mods
                            and iterm2.Modifier.CONTROL not in mods
                            and iterm2.Modifier.SHIFT not in mods
                        )
                        if is_h and (is_ctrl_opt or is_cmd_opt):
                            await toggle_current_tab()

        async def watch_connection_alive() -> None:
            # iterm2.run_forever leaves monitors hanging when the websocket dies.
            # Exit cleanly on disconnect so launchd respawns a fresh connection.
            while True:
                await asyncio.sleep(1.5)
                ws = getattr(connection, "websocket", None)
                if ws is None or getattr(ws, "closed", False) or not _iterm2_is_running():
                    os._exit(0)

        await asyncio.gather(
            monitor_new_sessions(),
            monitor_terminations(),
            monitor_toggle_shortcut(),
            watch_connection_alive(),
        )

    # Wait until iTerm2 is running, then run a single clean connection lifecycle.
    # On iTerm2 exit/disconnect, exit so launchd spawns a fresh process with a
    # fresh asyncio event loop and fresh auth cookie.
    while not _iterm2_is_running():
        time.sleep(1.5)
    time.sleep(0.8)

    os.environ.pop("ITERM2_COOKIE", None)
    os.environ.pop("ITERM2_KEY", None)
    try:
        iterm2.run_forever(main, retry=False)
    except KeyboardInterrupt:
        return
    except Exception:
        return
