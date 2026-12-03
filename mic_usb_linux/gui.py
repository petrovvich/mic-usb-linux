"""mic-usb-linux-gui: a small GTK 3 window laid out like RØDE Central's PodMic USB page.

Input gain, mute and monitoring on top; a Basic / Advanced switch; Basic shows the Depth, Sparkle and
Punch sliders; Advanced shows every block with its own on/off switch. Changes are written when a slider
is released (or a switch flipped), the way Central sends only what changed. Nothing needs saving: the mic
keeps its settings and writes them to flash when unplugged.
"""
import math
import sys

import gi

gi.require_version('Gtk', '3.0')
from gi.repository import GLib, Gtk  # noqa: E402

from . import tables  # noqa: E402
from .device import PodMic, PodMicError, SUPPORTED_FW  # noqa: E402
from .params import BY_KEY  # noqa: E402

ADVANCED = [
    ('Compressor', 'comp', ['comp.threshold', 'comp.ratio', 'comp.attack', 'comp.release', 'comp.gain']),
    ('Noise Gate', 'gate', ['gate.threshold', 'gate.attack', 'gate.hold', 'gate.release', 'gate.range',
                            'gate.hysteresis']),
    ('APHEX Aural Exciter', 'exciter', ['exciter.harmonics', 'exciter.tune']),
    ('APHEX Big Bottom', 'bigbottom', ['bigbottom.drive', 'bigbottom.tune']),
]
BASIC = [('Depth', 'basic.depth'), ('Sparkle', 'basic.sparkle'), ('Punch', 'basic.punch')]
LOG_KEYS = {'comp.attack', 'gate.attack'}      # wide ranges: slider moves on a log scale
STEP = {'gain': 1, 'basic.depth': 1, 'basic.sparkle': 1, 'basic.punch': 1, 'exciter.tune': 10,
        'bigbottom.tune': 1, 'comp.ratio': 0.05, 'gate.hold': 0.01, 'gate.release': 0.01}


class Window(Gtk.Window):
    def __init__(self, mic):
        super().__init__(title='mic-usb-linux')
        self.mic = mic
        self.sliders, self.switches = {}, {}
        self.shown = {}                  # last value read from or written to the mic, per key
        self.loading = True          # no writes while the window is being built
        self.set_default_size(560, -1)
        self.set_border_width(12)

        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        self.add(root)

        top = Gtk.Grid(column_spacing=12, row_spacing=6)
        self._slider_row(top, 0, 'Input gain', 'gain')
        row = Gtk.Box(spacing=18)
        for label, key in (('Mute', 'mute'), ('Monitoring', 'monitor'), ('High-pass filter', 'hpf')):
            row.pack_start(self._switch(label, key), False, False, 0)
        top.attach(row, 0, 1, 3, 1)
        root.pack_start(top, False, False, 0)

        mode_box = Gtk.Box(spacing=6)
        mode_box.pack_start(Gtk.Label(label='Processing'), False, False, 0)
        self.mode_buttons = {}
        group = None
        for mode in ('off', 'basic', 'advanced'):
            b = Gtk.RadioButton.new_with_label_from_widget(group, mode.capitalize())
            b.set_mode(False)            # look like toggle buttons, as Central's tabs
            group = group or b
            b.connect('toggled', self._on_mode, mode)
            self.mode_buttons[mode] = b
            mode_box.pack_start(b, False, False, 0)
        root.pack_start(mode_box, False, False, 0)

        self.stack = Gtk.Stack()
        self.stack.add_named(Gtk.Label(label='Processing is off: the mic sends its raw signal.'), 'off')
        basic = Gtk.Grid(column_spacing=12, row_spacing=6)
        for i, (label, key) in enumerate(BASIC):
            self._slider_row(basic, i, label, key)
        self.stack.add_named(basic, 'basic')
        adv = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        for title, block, keys in ADVANCED:
            frame = Gtk.Frame()
            head = Gtk.Box(spacing=8)
            head.pack_start(Gtk.Label(label=f'<b>{title}</b>', use_markup=True), False, False, 0)
            sw = Gtk.Switch()
            sw.connect('notify::active', self._on_switch, f'{block}.enable')
            self.switches[f'{block}.enable'] = sw
            head.pack_end(sw, False, False, 0)
            frame.set_label_widget(head)
            grid = Gtk.Grid(column_spacing=12, row_spacing=4, margin=8)
            for i, key in enumerate(keys):
                self._slider_row(grid, i, key.split('.')[1].capitalize(), key)
            frame.add(grid)
            adv.pack_start(frame, False, False, 0)
        self.stack.add_named(adv, 'advanced')
        root.pack_start(self.stack, False, False, 0)

        self.status = Gtk.Label(xalign=0)
        root.pack_start(self.status, False, False, 0)
        root.show_all()          # a Gtk.Stack can only switch to children that are shown
        self.load()
        GLib.timeout_add(500, self._poll)    # Central polls mute every 500 ms (the mic button can toggle it)

    # ---------- widgets ----------
    def _slider_row(self, grid, row, label, key):
        p = BY_KEY[key]
        log = key in LOG_KEYS
        lo, hi = (math.log10(p.lo), math.log10(p.hi)) if log else (p.lo, p.hi)
        step = (hi - lo) / 200 if log else STEP.get(key, (hi - lo) / 200)
        scale = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, lo, hi, step)
        scale.set_draw_value(False)
        scale.set_hexpand(True)
        value = Gtk.Label(xalign=1, width_chars=10)
        conv = (lambda x: 10 ** x) if log else (lambda x: x)
        scale.connect('value-changed', lambda s: value.set_text(p.show(conv(s.get_value()))))
        scale.connect('button-release-event', lambda s, e: self._write(key, conv(s.get_value())))
        scale.connect('key-release-event', lambda s, e: self._write(key, conv(s.get_value())))
        grid.attach(Gtk.Label(label=label, xalign=0, width_chars=11), 0, row, 1, 1)
        grid.attach(scale, 1, row, 1, 1)
        grid.attach(value, 2, row, 1, 1)
        self.sliders[key] = (scale, log)

    def _switch(self, label, key):
        box = Gtk.Box(spacing=6)
        box.pack_start(Gtk.Label(label=label), False, False, 0)
        sw = Gtk.Switch()
        sw.connect('notify::active', self._on_switch, key)
        self.switches[key] = sw
        box.pack_start(sw, False, False, 0)
        return box

    # ---------- device <-> widgets ----------
    def load(self):
        """Read everything from the mic, as Central does on connect."""
        self.loading = True
        try:
            for key, (scale, log) in self.sliders.items():
                v = self.shown[key] = BY_KEY[key].read(self.mic)
                scale.set_value(math.log10(v) if log else v)
                scale.emit('value-changed')
            for key, sw in self.switches.items():
                sw.set_active(BY_KEY[key].read(self.mic))
                self.shown[key] = sw.get_active()
            mode = BY_KEY['mode'].read(self.mic)
            self.mode_buttons[mode].set_active(True)
            self.stack.set_visible_child_name(mode)
            self._say('Read from the mic.')
        except PodMicError as e:
            self._say(f'Error: {e}')
        finally:
            self.loading = False

    def _write(self, key, value):
        if self.loading:
            return
        p = BY_KEY[key]
        if p.kind != 'bool' and p.kind != 'choice':
            value = min(max(value, p.lo), p.hi)
        if key in self.shown and p.show(value) == p.show(self.shown[key]):
            return               # like Central, send only what changed (e.g. a key release with no move)
        try:
            p.write(self.mic, value)
            self.shown[key] = p.read(self.mic)
            self._say(f'{key} = {p.show(self.shown[key])}')
            if key == 'mode' or key.startswith('basic.'):
                self.load()      # Basic sliders and mode changes rewrite Advanced values: show them
        except (PodMicError, ValueError) as e:
            self._say(f'Error: {e}')
            self.load()

    def _on_switch(self, sw, _pspec, key):
        self._write(key, sw.get_active())

    def _on_mode(self, button, mode):
        if button.get_active():
            self.stack.set_visible_child_name(mode)
            self._write('mode', mode)

    def _poll(self):
        try:
            muted = BY_KEY['mute'].read(self.mic)
            if self.switches['mute'].get_active() != muted:
                self.loading = True
                self.switches['mute'].set_active(muted)
                self.loading = False
        except PodMicError:
            pass
        return True

    def _say(self, text):
        self.status.set_text(text)


def ensure_tables():
    """The DSP tables are RØDE's data and are not shipped: offer to download them once."""
    if tables.available():
        return
    dialog = Gtk.MessageDialog(message_type=Gtk.MessageType.QUESTION, buttons=Gtk.ButtonsType.YES_NO,
                               text='Download the DSP tables?')
    dialog.format_secondary_text(
        'Compressor and exciter values need RØDE Central\'s encoder tables, which mic-usb-linux does not ship. '
        'Download them once from the podmicusb-doctor project on GitHub (CC BY 4.0)?')
    answer = dialog.run()
    dialog.destroy()
    if answer != Gtk.ResponseType.YES:
        sys.exit(1)
    try:
        tables.fetch()
    except PodMicError as e:
        err = Gtk.MessageDialog(message_type=Gtk.MessageType.ERROR, buttons=Gtk.ButtonsType.CLOSE, text=str(e))
        err.run()
        sys.exit(1)


def main():
    ensure_tables()
    try:
        mic = PodMic()
    except PodMicError as e:
        dialog = Gtk.MessageDialog(message_type=Gtk.MessageType.ERROR, buttons=Gtk.ButtonsType.CLOSE, text=str(e))
        dialog.run()
        sys.exit(1)
    win = Window(mic)
    if mic.firmware != SUPPORTED_FW:
        win.set_sensitive(False)
        win._say(f'Device version {mic.firmware_str} is not verified: read only.')
    win.connect('destroy', Gtk.main_quit)
    win.show_all()
    Gtk.main()
    mic.close()


if __name__ == '__main__':
    main()
