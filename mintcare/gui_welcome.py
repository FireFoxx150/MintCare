"""First-run welcome page: the three jobs, and a choice of how much detail to show.

Mixed into MintCareWindow. Shown on the first launch, until the user starts their first check-up.
"""

from gi.repository import Gtk

from .i18n import _, ngettext
from . import maintenance
# gui imports this module after defining these helpers, so they exist here (import gui, not this module, first)
from .gui import LEVEL_PAGES, LEVELS, NAV, card, hbox, label, vbox


class WelcomePage:
    def _build_welcome(self):
        page = vbox(14, "page")
        page.pack_start(self.page_header(
            "view-grid-symbolic", _("Welcome to MintCare"),
            _("Keep Linux Mint fast, tidy, and backed up without using a terminal."),
            [self.action_button(_("Preview Dashboard"), lambda: self.goto("dashboard"))]), False, False, 0)

        jobs = card("ecard")
        jobs.pack_start(label(_("Three simple jobs"), ("h2",)), False, False, 0)
        row = hbox(16)
        row.set_homogeneous(True)
        for title, text in ((_("1. Check"), _("Health score, free disk space and backup status.")),
                            (_("2. Fix"), _("Plain-word explanations before anything changes.")),
                            (_("3. Clean"), _("Measures junk first, so you pick what goes."))):
            col = vbox(4)
            col.pack_start(label(title, ("h3",)), False, False, 0)
            col.pack_start(label(text, ("muted",), wrap=True), False, False, 0)
            row.pack_start(col, True, True, 0)
        jobs.pack_start(row, False, False, 8)
        page.pack_start(jobs, False, False, 0)

        choice = card()
        choice.pack_start(label(_("Choose how much detail to show"), ("h2",)), False, False, 0)
        self._welcome_radios = {}
        group = None
        for key, title, desc in LEVELS:
            rb = Gtk.RadioButton.new_from_widget(group)
            group = group or rb
            pages = len(LEVEL_PAGES.get(key, [p for p, _t, _i in NAV]))
            text = _("{0} (recommended)").format(title) if key == "beginner" else title
            t = vbox(0)
            t.pack_start(label(text, ("h3",)), False, False, 0)
            t.pack_start(label(desc + " " + ngettext("{0} page.", "{0} pages.", pages).format(pages), ("faint",),
                               wrap=True), False, False, 0)
            rb.add(t)
            rb.set_active(key == "beginner")
            self._welcome_radios[key] = rb
            choice.pack_start(rb, False, False, 4)
        choice.pack_start(self.action_button(_("Start first check-up"), self._finish_welcome, primary=True,
                                             icon_name="emblem-favorite-symbolic"), False, False, 10)
        page.pack_start(choice, False, False, 0)
        return page

    def _finish_welcome(self):
        level = next(k for k, rb in self._welcome_radios.items() if rb.get_active())
        st = maintenance.load_settings()
        st["level"] = level
        st["first_run_completed"] = True
        maintenance.save_settings(st)
        self.prefs = st
        self.apply_level(level)
        self.goto("dashboard")
        self._health_scan()
