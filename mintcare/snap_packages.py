"""Snap packages: the old revisions snapd keeps after an update. They are disabled, take up space, and
can be removed with `snap remove --revision`. Removing one needs your password."""

import re

from .util import has_cmd, out, q

NAME = re.compile(r"^[a-z0-9][a-z0-9-]*$")


def available():
    return has_cmd("snap")


def old_revisions(text=None):
    """[(name, revision, version)] for every disabled revision. text: `snap list --all` output, for tests."""
    if text is None:
        text = out(["snap", "list", "--all"]) if available() else ""
    res = []
    for line in text.splitlines()[1:]:
        f = line.split()
        if len(f) >= 6 and "disabled" in f[-1] and f[2].isdigit():
            res.append((f[0], f[2], f[1]))
    return res


def removal_step(name, rev):
    """Root step removing one disabled revision. Refuses anything that isn't a snap name and a number."""
    if not NAME.match(name) or not str(rev).isdigit():
        raise ValueError(f"{name} {rev}")
    return (f"snap-rm-{name}-{rev}", f"Remove {name} {rev}", f"snap remove {q(name)} --revision={q(str(rev))}")
