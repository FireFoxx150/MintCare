"""Activity log page: a plain summary of what MintCare changed, the raw command output and the system journal.

Mixed into MintCareWindow.
"""

import os
import time
from pathlib import Path

from gi.repository import GLib, Gtk

from .i18n import _, ngettext
from . import __version__, maintenance
# gui imports this module after defining these helpers, so they exist here (import gui, not this module, first)
from .gui import card, css, hbox, icon, label, list_card, pill, scrolled, vbox
from .gui_maintenance import HISTORY_PILLS


class LogPage:
    log_filter = "all"

    def _build_log(self):
        page = vbox(14, "page")
        page.pack_start(self.page_header("utilities-terminal-symbolic", _("Activity log"),
                                         _("What MintCare changed, with the full output of every command."),
                                         [self.action_button(_("Export report"), self.export_activity)]),
                        False, False, 0)
        switch = Gtk.StackSwitcher(halign=Gtk.Align.START)
        stack = Gtk.Stack(transition_type=Gtk.StackTransitionType.CROSSFADE, vexpand=True)
        switch.set_stack(stack)
        stack.add_titled(self._summary_view(), "summary", _("Summary"))
        stack.add_titled(self._raw_view(), "raw", _("Raw output"))
        stack.add_titled(self._journal_view(), "journal", _("System journal"))
        page.pack_start(switch, False, False, 0)
        page.pack_start(stack, True, True, 0)
        return page

    def _summary_view(self):
        box = vbox(10)
        bar = hbox(8)
        group = None
        for key, text in (("all", _("All")), ("changes", _("Changes")), ("admin", _("Admin actions")),
                          ("errors", _("Errors"))):
            rb = Gtk.RadioButton.new_with_label_from_widget(group, text)
            group = group or rb
            rb.set_property("draw-indicator", False)
            css(rb, "mc-chip")
            rb.set_active(key == self.log_filter)
            rb.connect("toggled", self._log_filter_toggled, key)
            bar.pack_start(rb, False, False, 0)
        self.log_count = label("", ("faint",))
        bar.pack_end(self.log_count, False, False, 0)
        box.pack_start(bar, False, False, 0)
        c, self.log_list = list_card()
        box.pack_start(scrolled(c), True, True, 0)
        return box

    def _raw_view(self):
        c = card("tight")
        self.log_view = Gtk.TextView(editable=False, monospace=True, wrap_mode=Gtk.WrapMode.WORD_CHAR,
                                     left_margin=12, right_margin=12, top_margin=10, bottom_margin=10)
        css(self.log_view, "log")
        self.log_buf = self.log_view.get_buffer()
        self.log_buf.set_text(_('MintCare {0}\n').format(__version__))
        sw = Gtk.ScrolledWindow(vexpand=True)
        sw.add(self.log_view)
        c.pack_start(sw, True, True, 0)
        return c

    def _journal_view(self):
        box = vbox(10)
        bar = hbox(8)
        self.jr_scope = Gtk.ComboBoxText()
        for key, text in (("boot", _("This boot")), ("day", _("Last 24 hours")), ("week", _("Last 7 days"))):
            self.jr_scope.append(key, text)
        self.jr_scope.set_active_id("boot")
        self.jr_level = Gtk.ComboBoxText()
        for key, text in (("3", _("Errors")), ("4", _("Warnings and errors")), ("7", _("Everything"))):
            self.jr_level.append(key, text)
        self.jr_level.set_active_id("3")
        self.jr_find = Gtk.SearchEntry(placeholder_text=_("Filter by program or text…"))
        self.jr_scope.connect("changed", lambda *_x: self.load_journal())
        self.jr_level.connect("changed", lambda *_x: self.load_journal())
        self.jr_find.connect("activate", lambda *_x: self.load_journal())
        bar.pack_start(self.jr_scope, False, False, 0)
        bar.pack_start(self.jr_level, False, False, 0)
        bar.pack_start(self.jr_find, True, True, 0)
        bar.pack_end(self._btn(_("Refresh"), self.load_journal, icon_name="view-refresh-symbolic"), False, False, 0)
        box.pack_start(bar, False, False, 0)
        self.jr_view = Gtk.TextView(editable=False, monospace=True, wrap_mode=Gtk.WrapMode.WORD_CHAR,
                                    left_margin=12, right_margin=12, top_margin=10, bottom_margin=10)
        css(self.jr_view, "log")
        self.jr_buf = self.jr_view.get_buffer()
        sw = Gtk.ScrolledWindow(vexpand=True)
        sw.add(self.jr_view)
        c = card("tight")
        c.pack_start(sw, True, True, 0)
        box.pack_start(c, True, True, 0)
        return box

    def _log_filter_toggled(self, button, key):
        if button.get_active():
            self.log_filter = key
            self.render_activity()

    def render_activity(self):
        events = maintenance.filter_history(maintenance.history(300), self.log_filter)
        for child in self.log_list.get_children():
            child.destroy()
        self.log_count.set_text(ngettext("{0} entry", "{0} entries", len(events)).format(len(events)))
        if not events:
            r = Gtk.ListBoxRow(activatable=False)
            r.add(label(_("Nothing matches this filter yet."), ("muted",)))
            self.log_list.add(r)
        for ev in events:
            r = Gtk.ListBoxRow(activatable=False)
            r.add(self._activity_row(ev))
            self.log_list.add(r)
        self.log_list.show_all()

    def _activity_row(self, ev):
        ok = ev.get("ok", True)
        head = hbox(10)
        head.pack_start(icon("emblem-ok-symbolic" if ok else "dialog-error-symbolic", Gtk.IconSize.MENU,
                             "ok" if ok else "fail"), False, False, 0)
        head.pack_start(label(time.strftime("%d %b %H:%M", time.localtime(ev.get("ts", 0))), ("faint", "mono")),
                        False, False, 0)
        head.pack_start(label(ev.get("title", ""), ("muted",), ellipsize=True), True, True, 0)
        word, kind = HISTORY_PILLS.get(ev.get("kind"), ("other", "dim"))
        head.pack_end(pill(word, kind), False, False, 0)
        if ev.get("admin"):
            head.pack_end(pill(_("Admin"), "info"), False, False, 0)
        if not ok:
            head.pack_end(pill(_("failed"), "fail"), False, False, 0)
        expander = Gtk.Expander()
        expander.set_label_widget(head)
        drawer = css(vbox(0), "mc-cmd-drawer")
        drawer.pack_start(label(ev.get("detail") or _("No extra details were recorded for this step."),
                                ("mono",), wrap=True, selectable=True), False, False, 0)
        expander.add(drawer)
        return expander

    def export_activity(self):
        events = maintenance.filter_history(maintenance.history(300), self.log_filter)
        d = Gtk.FileChooserDialog(title=_("Export activity report"), transient_for=self,
                                  action=Gtk.FileChooserAction.SAVE)
        css(d, "mintcare")
        d.add_buttons(_("Cancel"), Gtk.ResponseType.CANCEL, _("Export"), Gtk.ResponseType.OK)
        d.set_do_overwrite_confirmation(True)
        d.set_current_folder(GLib.get_user_special_dir(GLib.UserDirectory.DIRECTORY_DOCUMENTS) or GLib.get_home_dir())
        d.set_current_name(f"MintCare-activity-{time.strftime('%Y-%m-%d')}.txt")
        priv = Gtk.CheckButton(label=_("Leave out personal details (user name, paths in your home folder)"),
                               active=True)
        extra = vbox(6)
        extra.pack_start(priv, False, False, 0)
        extra.show_all()
        d.set_extra_widget(extra)
        resp, path, private = d.run(), d.get_filename(), priv.get_active()
        d.destroy()
        if resp != Gtk.ResponseType.OK or not path:
            return
        if not path.lower().endswith(".txt"):
            path += ".txt"
        from . import report
        try:
            Path(path).write_text(report.activity_text(events, private))
        except OSError as e:
            self.log(_('Could not save the activity report: {0}').format(e))
            self.set_status(_('Could not save {0}').format(os.path.basename(path)), bad=True)
            return
        maintenance.record("other", _('Exported activity report ({0})').format(os.path.basename(path)))
        self.set_status(_('Activity report saved: {0}').format(os.path.basename(path)))

    def load_journal(self):
        from . import journal
        scope, level, text = self.jr_scope.get_active_id(), self.jr_level.get_active_id(), self.jr_find.get_text()

        def done(res):
            rc, rows = res or (1, [])
            if rc != 0 and not rows:
                msg = _("Couldn't read the system journal. Your account may need to be in the adm group.")
            elif not rows:
                msg = _("Nothing matches these filters.")
            else:
                msg = "\n".join(f"{t}  {who}: {m}" for t, who, m in rows)
            self.jr_buf.set_text(msg)
        self.bg(lambda: journal.browse(scope, level, text), done)
