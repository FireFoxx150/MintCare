"""Which desktop MintCare runs under, from XDG_CURRENT_DESKTOP. Desktop-specific settings are looked up here."""

import os

# desktops whose screen-lock setting we can read: the screensaver schema that holds lock-enabled
SCREEN_LOCK = {"cinnamon": "org.cinnamon.desktop.screensaver", "mate": "org.mate.screensaver"}


def current(env=None):
    names = (env if env is not None else os.environ).get("XDG_CURRENT_DESKTOP", "").lower().replace("x-", "")
    for d in ("cinnamon", "mate", "xfce"):
        if d in names:
            return d
    return "other"
