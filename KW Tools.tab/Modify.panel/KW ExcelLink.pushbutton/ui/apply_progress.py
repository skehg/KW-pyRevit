# -*- coding: utf-8 -*-

import os
import time
import traceback

from System import Action
from System.Windows.Input import Key
from System.Windows.Threading import DispatcherPriority
from pyrevit import forms

from core.apply_changes import ApplyCancelled


class ApplyProgressDialog(forms.WPFWindow):
    def __init__(self, owner):
        forms.WPFWindow.__init__(
            self, os.path.join(os.path.dirname(__file__), "apply_progress.xaml")
        )
        self.Owner = owner
        self.cancelled = False
        self._can_cancel = True
        self._allow_close = False
        self._started = False
        self._last_update = 0
        self._action = None
        self.result = None
        self.error = None
        self.error_traceback = ""
        self.Loaded += self._on_loaded
        self.Closing += self._on_closing

    def run(self, action):
        self._action = action
        self.ShowDialog()
        if self.error is not None:
            raise self.error
        return self.result

    def _on_loaded(self, sender, args):
        if self._started:
            return
        self._started = True
        try:
            self.check_cancel(force=True)
            self.result = self._action(self)
        except ApplyCancelled as exc:
            self.error = exc
        except Exception as exc:
            # Preserve the callback traceback for the host's error reporting.
            self.error = exc
            self.error_traceback = traceback.format_exc()
        finally:
            self._allow_close = True
            self.Close()

    def check_cancel(self, force=False):
        now = time.time()
        if force or now - self._last_update >= 0.05:
            self._last_update = now
            # Allow modal dialog input; model edits stay in ExternalEvent.
            self.Dispatcher.Invoke(Action(lambda: None), DispatcherPriority.Background)
        if self.cancelled:
            raise ApplyCancelled("Apply canceled.")

    def begin_commit(self):
        self.check_cancel(force=True)
        self._can_cancel = False
        self.btnCancel.IsEnabled = False
        self.lblStatus.Text = "Finishing..."

    def on_cancel(self, sender, args):
        if not self._can_cancel:
            return
        self.cancelled = True
        self.btnCancel.IsEnabled = False
        self.lblStatus.Text = "Canceling..."

    def on_key_down(self, sender, args):
        if args.Key == Key.Escape:
            args.Handled = True
            self.on_cancel(sender, args)

    def _on_closing(self, sender, args):
        if not self._allow_close:
            args.Cancel = True
            self.on_cancel(sender, args)
