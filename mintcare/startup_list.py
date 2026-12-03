"""Plain-text copy of the Startup page: the last boot's timings, the slowest services and the startup apps."""

from .i18n import _


def render(times, blame, apps, when, scrub=lambda text: text):
    """The Startup page as text. times and blame come from boot.times() and boot.blame(), apps from
    autostart.entries(). scrub is applied to the whole text, so the caller can leave out personal details."""
    names = ((_("Firmware"), "firmware"), (_("Boot loader"), "loader"), (_("Kernel"), "kernel"),
             ("initrd", "initrd"), (_("Services"), "userspace"))
    lines = [_("MintCare startup list, {0}").format(when), ""]
    if times.get("total"):
        parts = [f"{name} {times[key]:.1f} s" for name, key in names if times.get(key)]
        lines.append(_("Last boot: {0:.1f} s ({1})").format(times["total"], ", ".join(parts)))
        lines.append("")
    if blame:
        lines.append(_("Slowest to start:"))
        for r in blame:
            flags = ([_("blocks boot")] if r["critical"] else []) + ([_("disabled")] if r["enabled"] is False else [])
            lines.append("  " + _("{0:6.2f} s  {1}").format(r["secs"], r["unit"])
                         + (f" ({', '.join(flags)})" if flags else ""))
        lines.append("")
    normal = [a for a in apps if not a["essential"]]
    ess = [a for a in apps if a["essential"]]
    lines.append(_("Startup applications ({0} of {1} on)").format(sum(1 for a in normal if a["enabled"]), len(normal)))
    for a in normal:
        extra = [_("added by you")] if a["origin"] == "user" else []
        if a["delay"]:
            extra.append(_("starts {0} s after login").format(a["delay"]))
        lines.append("  {0}: {1}{2}".format(a["name"], _("on") if a["enabled"] else _("off"),
                                           f" ({', '.join(extra)})" if extra else ""))
        lines.append("      {0}".format(a["exec"]))
    lines.append("")
    lines.append(_("Desktop components ({0}, locked)").format(len(ess)))
    for a in ess:
        lines.append("  {0}: {1}".format(a["name"], _("on") if a["enabled"] else _("off")))
    return scrub("\n".join(lines)) + "\n"
