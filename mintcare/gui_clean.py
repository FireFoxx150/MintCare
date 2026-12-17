"""Clean page: junk measured and cleaned, plus the quick clean.

Mixed into MintCareWindow. Methods are moved here unchanged from gui.py.
"""

import os
import shutil
from gi.repository import GLib, Gtk
from . import cleaner, maintenance
from .i18n import _
from .util import human
from .widgets import Bar, EMERALD, describe
# gui imports this module after defining these helpers, so they exist here (import gui, not this module, first)
from .gui import card, hbox, icon, label, list_card, pill, scrolled, vbox


class CleanPage:
    def _build_clean(self):
        page = vbox(14, "page")
        page.pack_start(self.page_header(
            "user-trash-symbolic", _("Clean"),
            _("Measures junk first, then removes only what you select."),
            [self.action_button(_("Rescan"), self.run_clean_scan, icon_name="view-refresh-symbolic")]),
            False, False, 0)

        # the three steps: measure, review and select, then confirm and remove
        steps = hbox(8)
        self.clean_steps = []
        for i, text in enumerate((_("1 Measure junk"), _("2 Review & select"), _("3 Confirm & remove"))):
            if i:
                steps.pack_start(icon("go-next-symbolic", Gtk.IconSize.MENU, "faint"), False, False, 0)
            st = label(text, ("mc-step",))
            self.clean_steps.append(st)
            steps.pack_start(st, False, False, 0)
        page.pack_start(steps, False, False, 0)
        self._set_clean_step(1)

        # summary bar above the list, so the one button that starts removal needs no scrolling
        hero = card("ecard")
        hr = hbox(16)
        left = vbox(2)
        left.pack_start(label(_("SELECTED TO REMOVE"), ("kicker",)), False, False, 0)
        self.clean_big = label("…", ("big",))
        left.pack_start(self.clean_big, False, False, 0)
        hr.pack_start(left, False, False, 0)
        right = vbox(6)
        right.set_valign(Gtk.Align.CENTER)
        self.clean_total = label(_("Scanning…"), ("muted",), wrap=True)
        right.pack_start(self.clean_total, False, False, 0)
        self.clean_bar = Bar(EMERALD, 8)
        right.pack_start(self.clean_bar, False, False, 0)
        hr.pack_start(right, True, True, 0)
        hero.pack_start(hr, False, False, 0)
        page.pack_start(hero, False, False, 0)

        # two settings that change what the cache and unused-project scans find; Rescan applies them
        opts = card("ecard")
        oh = hbox(10)
        oh.pack_start(label(_("Remove cache files untouched for"), ("muted",)), False, False, 0)
        self.clean_days = describe(Gtk.SpinButton.new_with_range(cleaner.CACHE_MIN_DAYS, 3650, 1),
                                   _("Days a cache file must go untouched before it is removed"))
        self.clean_days.set_value(cleaner.cache_days())
        self.clean_days.connect("value-changed", self._set_cache_days)
        oh.pack_start(self.clean_days, False, False, 0)
        oh.pack_start(label(_("days"), ("muted",)), False, False, 0)
        self.clean_skip_box = vbox(4)
        oh.pack_start(self.clean_skip_box, True, True, 0)
        oh.pack_end(self.action_button(_("Skip a folder…"), self._skip_folder), False, False, 0)
        opts.pack_start(oh, False, False, 0)
        page.pack_start(opts, False, False, 0)
        self._refresh_skipped()

        c, lb = list_card()
        self.clean_checks, self.clean_sizes, self.clean_details, self.clean_bytes = {}, {}, {}, {}
        self.clean_scripts = {}                 # what Clean runs for each item, as its latest measure found it
        for item in cleaner.ITEMS:
            if not item.available():
                continue
            row = Gtk.ListBoxRow(activatable=False)
            box = hbox(12)
            cb = Gtk.CheckButton(active=item.default, valign=Gtk.Align.CENTER)
            describe(cb, item.title)
            cb.connect("toggled", lambda *_x: self._update_clean_total())
            self.clean_checks[item.id] = cb
            box.pack_start(cb, False, False, 0)
            text = vbox(2)
            th = hbox(8)
            th.pack_start(label(item.title, ("h3",)), False, False, 0)
            tier, kind = ((_("Admin needed"), "warn") if item.root_script else
                          (_("Safe to remove"), "ok") if item.default else (_("Optional"), "dim"))
            th.pack_start(pill(tier, kind), False, False, 0)
            text.pack_start(th, False, False, 0)
            det = label(item.description, ("muted",), wrap=True)
            self.clean_details[item.id] = det
            text.pack_start(det, False, False, 0)
            box.pack_start(text, True, True, 0)
            size = label("…", ("stat-val",), xalign=1.0)
            self.clean_sizes[item.id] = size
            box.pack_end(size, False, False, 0)
            row.add(box)
            lb.add(row)
            self.clean_rows = getattr(self, "clean_rows", {})
            self.clean_rows[item.id] = row
        page.pack_start(c, False, False, 0)
        # sticky bottom bar: the total and the one button that removes, visible while the list scrolls
        bar = card("ecard")
        bh = hbox(12)
        self.clean_bottom = label("", ("muted",))
        bh.pack_start(self.clean_bottom, True, True, 0)
        bh.pack_end(self.action_button(_("Review & remove"), self.run_clean, primary=True,
                                       icon_name="user-trash-symbolic"), False, False, 0)
        bar.pack_start(bh, False, False, 0)
        outer = vbox(0)
        outer.pack_start(scrolled(page), True, True, 0)
        outer.pack_end(bar, False, False, 0)
        return outer

    def _set_cache_days(self, spin):
        st = maintenance.load_settings()
        st["cache_days"] = int(spin.get_value())
        maintenance.save_settings(st)

    def _refresh_skipped(self):
        for w in self.clean_skip_box.get_children():
            self.clean_skip_box.remove(w)
        skipped = cleaner.stale_skip()
        if not skipped:
            self.clean_skip_box.pack_start(label(_("No folders are skipped for unused projects."), ("muted",),
                                                 wrap=True), False, False, 0)
        for path in skipped:
            row = hbox(8)
            row.pack_start(label(path, ("muted", "mono"), wrap=True), True, True, 0)
            row.pack_end(self.action_button(_("Stop skipping"), lambda p=path: self._unskip(p)), False, False, 0)
            self.clean_skip_box.pack_start(row, False, False, 0)
        self.clean_skip_box.show_all()

    def _skip_folder(self):
        path = self._pick_folder(_("Skip this folder for unused projects"))
        if not path:
            return
        st = maintenance.load_settings()
        st["stale_skip"] = sorted(set(cleaner.stale_skip()) | {os.path.normpath(path)})
        maintenance.save_settings(st)
        self._refresh_skipped()
        self.run_clean_scan()

    def _unskip(self, path):
        st = maintenance.load_settings()
        st["stale_skip"] = [p for p in cleaner.stale_skip() if p != path]
        maintenance.save_settings(st)
        self._refresh_skipped()
        self.run_clean_scan()

    def _set_clean_step(self, n):
        """Highlight step n (1 to 3) of the Clean flow; the steps before it read as done."""
        for i, st in enumerate(self.clean_steps, start=1):
            ctx = st.get_style_context()
            for cls in ("mc-step-active", "mc-step-done"):
                ctx.remove_class(cls)
            if i == n:
                ctx.add_class("mc-step-active")
            elif i < n:
                ctx.add_class("mc-step-done")

    def run_clean_scan(self):
        def work():
            return {i.id: cleaner.measure(i) for i in cleaner.ITEMS if i.id in self.clean_checks}

        def done(res):
            if not res:
                return
            for iid, (size, detail, script) in res.items():
                item = cleaner.BY_ID[iid]
                self.clean_scripts[iid] = script
                self.clean_bytes[iid] = size or 0
                self.clean_sizes[iid].set_text(human(size) if size else ("—" if size is None else "0 B"))
                self.clean_details[iid].set_text(f"{item.description} {detail}.")
            self._update_clean_total()
            self._set_clean_step(2)
            maintenance.record_cache_size(sum(self.clean_bytes.values()))
            grown = maintenance.cache_growth()
            if grown and grown[0] > 1 << 20:
                self.clean_total.set_text(self.clean_total.get_text() + "\n" + _(
                    "Junk has grown by {0} in the last {1:.0f} days.").format(human(grown[0]), grown[1]))
        self.in_thread(_("Measuring junk…"), work, done)
        return False

    def _update_clean_total(self):
        total = sum(self.clean_bytes.get(i, 0) for i, cb in self.clean_checks.items() if cb.get_active())
        everything = sum(self.clean_bytes.values()) or 1
        n = sum(1 for cb in self.clean_checks.values() if cb.get_active())
        self.clean_big.set_text(human(total))
        self.clean_bottom.set_text(_("{0} to remove · {1} selected").format(human(total), n))
        self.clean_total.set_text(_("{0} of {1} items selected. Items shown as “—” can't be measured in advance and may free more.").format(n, len(self.clean_checks)))
        self.clean_bar.set_value(100 * total / everything)

    def run_clean(self):
        sel = [cleaner.BY_ID[i] for i, cb in self.clean_checks.items() if cb.get_active()]
        if not sel:
            return
        self._set_clean_step(3)
        lines = "\n".join(f"• {GLib.markup_escape_text(i.title)}  {human(self.clean_bytes.get(i.id, 0))}"
                          for i in sel)
        admin = any(i.root_script for i in sel)
        body = _("Selected items:") + "\n" + lines + "\n\n" + (
            _("An administrator password will be asked for.") + "\n" if admin else "") + \
            _("Removed files cannot be restored by MintCare.")
        if not self.confirm(_("Remove the selected items?"), body):
            self._set_clean_step(2)
            return
        if any(i.id == "trash" for i in sel) and not self.confirm(
                _("Empty the Trash?"), _("Files in the Trash will be permanently deleted.")):
            self._set_clean_step(2)
            return
        root = [(i.id, i.title, i.root_script) for i in sel if i.root_script]
        scripts = {i.id: self.clean_scripts.get(i.id, i.user_script) for i in sel}
        user = [(i.id + "-user", i.title, scripts[i.id]) for i in sel if scripts[i.id]]
        # an open browser's cache is skipped; offer to close it first, and do nothing if the user says no
        open_browsers = [b for b in map(cleaner.browser_of, [i.id for i in sel]) if b and cleaner.running(b[3])]
        if open_browsers and self.confirm(
                _("Close the open browser?"),
                _("{0} is open. Close it so its cache can be cleared? Unsaved work in it is lost.").format(
                    ", ".join(b[1] for b in open_browsers))):
            user = [(f"close-{b[0]}", _("Close {0}").format(b[1]), cleaner.close_browser_script(b[3]))
                    for b in open_browsers] + user
        before = shutil.disk_usage("/").free

        def done(results):
            freed = shutil.disk_usage("/").free - before
            self.notify_done(results or {}, _("Clean-up"))
            if freed > 0:
                self.set_status(_('Freed {0}').format(human(freed)))
                self.log(_('Freed {0} on /').format(human(freed)))
            self.run_clean_scan()
            self.run_diagnose()
        self.in_thread(_("Cleaning…"), lambda: self.execute(root, user, "Clean"), done)

    def quick_clean(self):
        self.goto("clean")
        self.run_clean()
