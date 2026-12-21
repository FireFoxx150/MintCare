"""Hardware drivers: the recommended driver for each device that isn't installed yet. Read-only here;
Driver Manager applies the change, with your password."""

import re

from .util import has_cmd, out, run


def available():
    return has_cmd("ubuntu-drivers")


def parse(text):
    """[(device, driver)] for each device's recommended driver, from `ubuntu-drivers devices` output."""
    res, model = [], ""
    for raw in text.splitlines():
        line = raw.strip()
        if line.startswith("=="):
            model = ""
            continue
        key, _sep, value = line.partition(":")
        key, value = key.strip(), value.strip()
        if key == "model":
            model = value
        elif key == "driver" and value.endswith("recommended"):
            res.append((model, value.split(" - ")[0].strip()))
    return res


def installed(package):
    return "install ok installed" in run(["dpkg-query", "-W", "-f=${Status}", package])[1]


def pending(text=None):
    """[(device, driver)] whose recommended driver is not installed. text: `ubuntu-drivers devices`, for tests."""
    if text is None:
        text = out(["ubuntu-drivers", "devices"]) if available() else ""
    return [(model, driver) for model, driver in parse(text) if re.match(r"^[\w.+-]+$", driver)
            and not installed(driver)]
