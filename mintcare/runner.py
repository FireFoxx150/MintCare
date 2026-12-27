"""Run batches of shell steps, root steps through a single pkexec prompt."""

import collections
import fcntl
import os
import secrets
import shlex
from .i18n import _
import subprocess

BEGIN, END = "@@MINTCARE-BEGIN", "@@MINTCARE-END"
HELPER = "/usr/lib/mintcare/mintcare-root"
# An absolute path, so a pkexec earlier in a user's PATH never receives the batch.
PKEXEC = "/usr/bin/pkexec"
# Runs the batch that arrives on stdin, from a private copy in a folder only its owner can write to.
# packaging/mintcare-root has the same logic; keep the two in step.
ROOT_RUN = (
    'work=$(mktemp -d /tmp/mintcare-batch.XXXXXXXX) || exit 1\n'
    'trap \'rm -rf -- "$work"\' EXIT\n'
    'cat > "$work/batch.sh" && [ -s "$work/batch.sh" ] && /bin/bash "$work/batch.sh" </dev/null\n'
)


# A failed step with one of these ids stops the batch, so the changes after it never run. The Timeshift
# snapshot is the one: a change made without the snapshot the user asked for is not a change they agreed to.
GATE_IDS = {"snapshot"}


def _script(steps, token):
    parts = ["#!/bin/bash", "export DEBIAN_FRONTEND=noninteractive LC_ALL=C"]
    for sid, title, body in steps:
        parts.append(f'echo "{BEGIN} {token} {sid}"\necho {shlex.quote("==> " + title)}\n'
                     f"(\n{body}\n) </dev/null 2>&1\n"
                     f'rc=$?\necho "{END} {token} {sid} $rc"')
        if sid in GATE_IDS:
            parts.append('[ "$rc" -eq 0 ] || exit 1')
    return "\n".join(parts) + "\n"


def _sealed(text):
    """The batch in an in-memory file, sealed read-only and rewound to the start.

    Sealing happens before the password prompt, so root runs the bytes the user
    approved, whatever else runs as the same user in the meantime.
    """
    fd = os.memfd_create("mintcare-batch", os.MFD_CLOEXEC | os.MFD_ALLOW_SEALING)
    try:
        with os.fdopen(fd, "wb", closefd=False) as f:
            # A name that is not UTF-8 reaches here as surrogates; surrogateescape writes back the bytes it came from.
            f.write(text.encode(errors="surrogateescape"))
        fcntl.fcntl(fd, fcntl.F_ADD_SEALS,
                    fcntl.F_SEAL_SEAL | fcntl.F_SEAL_SHRINK | fcntl.F_SEAL_GROW | fcntl.F_SEAL_WRITE)
        os.lseek(fd, 0, os.SEEK_SET)
    except BaseException:
        os.close(fd)
        raise
    return fd


def display_text(text):
    """Text that GTK can show: bytes that were not UTF-8 arrive as surrogates and show as U+FFFD."""
    return "".join("\N{REPLACEMENT CHARACTER}" if "\ud800" <= c <= "\udfff" else c for c in text)


def run_steps(steps, root, on_line=print, tails=None):
    """steps: list of (id, title, script). Returns {id: returncode}.

    on_line(text) receives human-readable output as it streams. tails, if given, is filled with the last
    few output lines of each step, so a failure can be explained in the history.
    A cancelled/failed pkexec authentication yields rc 126/127 for every step.
    """
    if not steps:
        return {}
    token = secrets.token_hex(16)          # unknown to the steps' output, so it can't forge a result
    batch = _sealed(_script(steps, token))
    if root and os.geteuid() != 0:
        # The .deb ships a helper with its own polkit action, so the prompt
        # names MintCare; running from source falls back to plain bash.
        cmd = [PKEXEC, HELPER] if os.access(HELPER, os.X_OK) else [PKEXEC, "/bin/bash", "-c", ROOT_RUN]
    else:
        cmd = ["/bin/bash", "-c", ROOT_RUN]
    results = {}
    try:
        # Root output can hold bytes that are not UTF-8; they show as U+FFFD rather than stop the batch.
        with subprocess.Popen(cmd, stdin=batch, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                              text=True, errors="replace", bufsize=1) as p:
            prc = _stream(p, results, on_line, tails, token)
    finally:
        os.close(batch)
    for sid, _t, _b in steps:
        if sid not in results:
            results[sid] = prc or 1
    if any(results[sid] != 0 for sid, _t, _b in steps if sid in GATE_IDS):
        on_line(_("The snapshot failed, so the changes after it were not made."))
    if prc in (126, 127) and not any(rc == 0 for rc in results.values()):
        on_line(_("Authentication was cancelled or failed."))
    return results


def _stream(p, results, on_line, tails=None, token=""):
    current = None
    for line in p.stdout:
        line = line.rstrip("\n")
        parts = line.split()
        if len(parts) == 3 and parts[0] == BEGIN and parts[1] == token:
            current = parts[2]
            continue
        before, _mark, rest = line.partition(f"{END} {token} ")    # output with no final newline shares the marker's line
        ended = rest.split()
        if len(ended) == 2 and ended[1].isdigit():
            line = before
        else:
            ended = []
        spam = line.startswith("(Reading database ...") and "files and directories" not in line     # dpkg progress
        if not spam and (line or not ended):
            if tails is not None and current:
                tails.setdefault(current, collections.deque(maxlen=3)).append(line)
            on_line(line)
        if ended:
            results[ended[0]] = int(ended[1])
            on_line("    ✔ done" if ended[1] == "0" else f"    ✖ failed (exit {ended[1]})")
    return p.wait()
