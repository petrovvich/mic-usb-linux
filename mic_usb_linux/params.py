"""Parameter registry: where each setting lives on the wire and how its value is encoded.

Encodings follow the reverse-engineered spec of the podmicusb-doctor project (research/protocol/
podmic-usb-hid-spec.md, sections 5, 6 and 10). The firmware does not range-check DSP values, so every
value is validated here before it is encoded.
"""
import math
import struct

from . import tables as T

# DSP blocks (Report 0x04 target ids)
COMP, GATE, EXCITER, BIGBOTTOM = 0, 1, 2, 3


def _u32(v):
    return struct.pack('<I', v & 0xFFFFFFFF)


def _rd_u32(b, off=0):
    return struct.unpack_from('<I', b, off)[0]


def _rd_i32(b, off=0):
    return struct.unpack_from('<i', b, off)[0]


def _q31(x):
    raw = int(x * 2 ** 31)
    return min(raw, 0x7FFFFFFF)


def _table_index(table, raw):
    """Index of the table entry closest to raw (Central decodes reads the same way)."""
    return min(range(256), key=lambda i: (abs(table[i] - raw), i))


class Param:
    """A setting: key, unit, range, how to read it and how to write it."""

    def __init__(self, key, desc, unit, lo, hi, get, set_, fmt='{:.1f}', kind='float', choices=()):
        self.key, self.desc, self.unit, self.lo, self.hi = key, desc, unit, lo, hi
        self._get, self._set, self.fmt, self.kind, self.choices = get, set_, fmt, kind, choices

    def parse(self, text):
        if self.kind == 'choice':
            t = str(text).lower()
            if t not in self.choices:
                raise ValueError(f'{self.key}: expected {"|".join(self.choices)}, got {text!r}')
            return t
        if self.kind == 'bool':
            t = str(text).lower()
            if t in ('1', 'on', 'true', 'yes'):
                return True
            if t in ('0', 'off', 'false', 'no'):
                return False
            raise ValueError(f'{self.key}: expected on/off, got {text!r}')
        v = float(text)
        if not self.lo <= v <= self.hi:
            raise ValueError(f'{self.key}: {v} is outside {self.lo}..{self.hi} {self.unit}')
        return v

    def read(self, mic):
        return self._get(mic)

    def write(self, mic, value):
        if self._set is None:
            raise ValueError(f'{self.key} is read-only')
        self._set(mic, value)

    def show(self, value):
        if self.kind == 'bool':
            return 'on' if value else 'off'
        if self.kind == 'choice':
            return value
        return (self.fmt.format(value) + (' ' + self.unit if self.unit else '')).strip()


def _idx(x):
    """Central truncates to a 0..255 index; the epsilon keeps a value that was read back (i.e. exactly
    on an index) from dropping one step through float rounding, so read -> write is a no-op."""
    return max(0, min(255, int(x + 1e-6)))


# ---------- helpers that build get/set closures ----------
def dsp_bool(target, sub=0):
    return (lambda m: bool(m.dsp_get(target, sub)[0]),
            lambda m, v: m.dsp_set(target, sub, bytes([1 if v else 0])))


def dsp_table(target, sub, name, to_index, from_index):
    """`name` is a table in mic_usb_linux.tables, resolved on use (the tables are downloaded, not shipped)."""
    def get(m):
        return from_index(_table_index(getattr(T, name), _rd_u32(m.dsp_get(target, sub))))

    def set_(m, v):
        m.dsp_set(target, sub, _u32(getattr(T, name)[to_index(v) & 0xFF]))
    return get, set_


def dsp_linear_byte(target, sub, lo, hi):
    def get(m):
        return lo + m.dsp_get(target, sub)[0] / 255 * (hi - lo)

    def set_(m, v):
        m.dsp_set(target, sub, bytes([_idx((v - lo) / (hi - lo) * 255)]))
    return get, set_


def dsp_q31(target, sub, enc, dec):
    def get(m):
        raw = _rd_i32(m.dsp_get(target, sub))
        return dec(raw / 2 ** 31)

    def set_(m, v):
        m.dsp_set(target, sub, struct.pack('<i', _q31(enc(v))))
    return get, set_


def dsp_hd(target, sub):
    """Harmonics / Drive: fine u32 from T_hd + coarse byte; reads decode the coarse byte."""
    def get(m):
        return m.dsp_get(target, sub)[4] / 255 * 100

    def set_(m, v):
        b = _idx(v / 100 * 255)
        m.dsp_set(target, sub, _u32(T.T_hd[b]) + bytes([b]))
    return get, set_


def exciter_tune():
    def get(m):
        return 600 + m.dsp_get(EXCITER, 2)[8] / 255 * 4400

    def set_(m, v):
        b = _idx((v - 600) / 4400 * 255)
        m.dsp_set(EXCITER, 2, _u32(T.T_tuneA[b]) + _u32(T.T_tuneB[b]) + bytes([b]))
    return get, set_


def param_bool(pid):
    return (lambda m: bool(m.param_get(pid)[0]),
            lambda m, v: m.param_set(pid, 1 if v else 0))


def basic_slider(index):
    def get(m):
        r = m.param_get(0x0C, index)      # reply value: [index, value]
        return float(r[1])

    def set_(m, v):
        m.param_set(0x0C, index, int(round(v)))
        if get_mode(m) == 'basic':
            write_basic_derived(m, index, v)
    return get, set_


# ---------- Basic mode, exactly as RØDE Central does it (spec section 9) ----------
# The firmware only stores the three slider values; Central itself writes the Advanced parameters
# behind each slider. So does this tool.
BASIC_KEYS = ('basic.depth', 'basic.sparkle', 'basic.punch')


def basic_derived(index, v):
    """Advanced settings that Basic slider `index` (0 Depth, 1 Sparkle, 2 Punch) sets to value v (0..100)."""
    if index == 0:
        return {'bigbottom.enable': True, 'bigbottom.drive': 0.9 * v}
    if index == 1:
        return {'exciter.enable': True, 'exciter.harmonics': 0.9 * v}
    p = v / 100
    return {'comp.enable': True, 'comp.threshold': -14 - 16 * p, 'comp.gain': 3 * p,
            'gate.enable': True, 'gate.threshold': 10 * p - 45, 'gate.range': -13 * p}


def write_basic_derived(m, index, v):
    for key, value in basic_derived(index, v).items():
        BY_KEY[key].write(m, value)


def get_mode(m):
    if not m.param_get(0x0D)[0]:
        return 'off'
    return 'advanced' if m.param_get(0x0B)[0] else 'basic'


def set_mode(m, mode):
    """off: processing bypassed; basic: Depth/Sparkle/Punch; advanced: every block by hand."""
    if mode == 'off':
        m.param_set(0x0D, 0)
        return
    m.param_set(0x0D, 1)
    m.param_set(0x0B, 1 if mode == 'advanced' else 0)
    if mode == 'basic':          # like Central: going back to Basic re-applies the stored sliders
        for index in range(3):
            write_basic_derived(m, index, float(m.param_get(0x0C, index)[1]))


def gate_attack_enc(ms):
    w = 5 / (48000 * ms / 1000)
    c = math.cos(w)
    return c - 1 + math.sqrt(c * c - 4 * c + 3)


def gate_attack_dec(x):
    # inverse of x = c - 1 + sqrt(c^2 - 4c + 3)  ->  c = ((x+1)^2 - 3) / (2x - 2)
    c = ((x + 1) ** 2 - 3) / (2 * x - 2)
    w = math.acos(max(-1.0, min(1.0, c)))
    return 5 / (48000 * w) * 1000 if w else float('inf')


def db_to_lin(db):
    return 10 ** (db / 20)


def lin_to_db(x):
    return 20 * math.log10(x) if x > 0 else -math.inf


def _gain_param():
    from .device import gain_get, gain_set, GAIN_MIN, GAIN_MAX
    return Param('gain', 'input gain (USB Audio, ALSA mixer)', 'dB', GAIN_MIN, GAIN_MAX,
                 lambda m: float(gain_get()), lambda m, v: gain_set(v), fmt='{:.0f}')


PARAMS = [
    _gain_param(),
    Param('mode', 'processing mode as in RØDE Central: off | basic (Depth/Sparkle/Punch) | advanced', '',
          0, 0, get_mode, set_mode, kind='choice', choices=('off', 'basic', 'advanced')),
    Param('processing', 'low level: processing on/off (prefer "mode")', '', 0, 1, *param_bool(0x0D), kind='bool'),
    Param('advanced', 'low level: advanced flag, does not re-apply Basic sliders (prefer "mode")', '', 0, 1,
          *param_bool(0x0B), kind='bool'),
    Param('hpf', 'high-pass filter (2nd order, -3 dB at ~54 Hz)', '', 0, 1, *param_bool(0x01), kind='bool'),

    Param('basic.depth', 'Basic slider Depth (drives Big Bottom)', '%', 0, 100, *basic_slider(0), fmt='{:.0f}'),
    Param('basic.sparkle', 'Basic slider Sparkle (drives Aural Exciter)', '%', 0, 100, *basic_slider(1),
          fmt='{:.0f}'),
    Param('basic.punch', 'Basic slider Punch (drives Compressor + Noise Gate)', '%', 0, 100, *basic_slider(2),
          fmt='{:.0f}'),

    Param('comp.enable', 'compressor on/off', '', 0, 1, *dsp_bool(COMP), kind='bool'),
    Param('comp.threshold', 'compressor threshold', 'dB', -60, 0,
          *dsp_table(COMP, 1, 'T_thr', lambda db: _idx((1 - (db + 60) / 60) * 255), lambda i: -60 * i / 255)),
    Param('comp.ratio', 'compressor ratio', ':1', 1.5, 4.5, *dsp_linear_byte(COMP, 2, 1.5, 4.5), fmt='{:.2f}'),
    Param('comp.attack', 'compressor attack', 'ms', 0.1, 10,
          *dsp_table(COMP, 3, 'T_att', lambda ms: _idx(math.log10(ms / 0.1) / 2 * 255),
                     lambda i: 0.1 * 10 ** (2 * i / 255)), fmt='{:.2f}'),
    Param('comp.release', 'compressor release', 'ms', 5, 200,
          *dsp_table(COMP, 4, 'T_rel', lambda ms: _idx(math.log10(ms / 5) / math.log10(40) * 255),
                     lambda i: 5 * 40 ** (i / 255))),
    Param('comp.gain', 'compressor make-up gain', 'dB', 0, 9,
          *dsp_table(COMP, 5, 'T_gain', lambda db: _idx(db / 9 * 255), lambda i: 9 * i / 255), fmt='{:.2f}'),

    Param('gate.enable', 'noise gate on/off', '', 0, 1, *dsp_bool(GATE), kind='bool'),
    Param('gate.threshold', 'noise gate threshold', 'dB', -60, 0, *dsp_q31(GATE, 1, db_to_lin, lin_to_db)),
    Param('gate.attack', 'noise gate attack', 'ms', 0.1, 1000, *dsp_q31(GATE, 2, gate_attack_enc, gate_attack_dec),
          fmt='{:.1f}'),
    Param('gate.hold', 'noise gate hold', 's', 0.05, 2,
          *dsp_q31(GATE, 3, lambda s: 1 / (48000 * s), lambda x: 1 / (48000 * x)), fmt='{:.3f}'),
    Param('gate.release', 'noise gate release (decay)', 's', 0.05, 2,
          *dsp_q31(GATE, 4, lambda s: 1 / (48000 * s), lambda x: 1 / (48000 * x)), fmt='{:.3f}'),
    Param('gate.range', 'noise gate range (attenuation when closed)', 'dB', -100, 0,
          *dsp_q31(GATE, 5, db_to_lin, lin_to_db)),
    Param('gate.hysteresis', 'noise gate hysteresis', '%', 0, 100,
          *dsp_q31(GATE, 6, lambda p: 10 ** ((-1 - 7 * p / 100) / 20),
                   lambda x: (-20 * math.log10(x) - 1) / 7 * 100), fmt='{:.0f}'),

    Param('exciter.enable', 'APHEX Aural Exciter on/off', '', 0, 1, *dsp_bool(EXCITER), kind='bool'),
    Param('exciter.harmonics', 'Aural Exciter harmonics (mix)', '%', 0, 100, *dsp_hd(EXCITER, 1), fmt='{:.0f}'),
    Param('exciter.tune', 'Aural Exciter tune', 'Hz', 600, 5000, *exciter_tune(), fmt='{:.0f}'),

    Param('bigbottom.enable', 'APHEX Big Bottom on/off', '', 0, 1, *dsp_bool(BIGBOTTOM), kind='bool'),
    Param('bigbottom.drive', 'Big Bottom drive', '%', 0, 100, *dsp_hd(BIGBOTTOM, 1), fmt='{:.0f}'),
    Param('bigbottom.tune', 'Big Bottom tune', 'Hz', 60, 312, *dsp_linear_byte(BIGBOTTOM, 2, 60, 312),
          fmt='{:.0f}'),

    Param('monitor', 'direct monitoring (mic -> headphones)', '', 0, 1, *param_bool(0x03), kind='bool'),
    Param('monitor.mix', 'mic level in headphone mix (0..100, 91 = 0 dB)', '', 0, 100,
          lambda m: float(m.param_get(0x04)[0]), lambda m, v: m.param_set(0x04, int(round(v))), fmt='{:.0f}'),
    Param('mute', 'mic mute (not persisted)', '', 0, 1, *param_bool(0x08), kind='bool'),
]
BY_KEY = {p.key: p for p in PARAMS}

# Factory defaults of firmware 1.1.9 (spec section 11.2)
PRESETS = {
    'factory': {
        'hpf': 'off', 'mode': 'advanced',
        'comp.enable': 'on', 'comp.threshold': -24.9, 'comp.ratio': 1.99, 'comp.attack': 0.69,
        'comp.release': 20.9, 'comp.gain': 1.98,
        'gate.enable': 'off', 'gate.threshold': -38, 'gate.attack': 30, 'gate.hold': 0.305,
        'gate.release': 0.2, 'gate.range': -9, 'gate.hysteresis': 20,
        'exciter.enable': 'on', 'exciter.harmonics': 69.8, 'exciter.tune': 3499,
        'bigbottom.enable': 'on', 'bigbottom.drive': 64.7, 'bigbottom.tune': 90,
        # Then Basic, as the mic ships. Like Central, Basic re-applies the sliders, which turns the gate on
        # (Punch 70: gate -38 dB, range -9 dB) where the untouched factory state has it off.
        'basic.depth': 75, 'basic.sparkle': 80, 'basic.punch': 70,
        'mode': 'basic',
    },
    # Spoken word / streaming, mic 5-10 cm from the mouth. Gate closes on room noise (~-55 dBFS here)
    # but only by 20 dB, so pauses sound natural instead of dead silent.
    'stream': {
        'gain': 63, 'mode': 'advanced', 'hpf': 'on',
        'comp.enable': 'on', 'comp.threshold': -30, 'comp.ratio': 3, 'comp.attack': 2,
        'comp.release': 60, 'comp.gain': 8,
        'gate.enable': 'on', 'gate.threshold': -48, 'gate.attack': 5, 'gate.hold': 0.3,
        'gate.release': 0.25, 'gate.range': -20, 'gate.hysteresis': 20,
        'exciter.enable': 'on', 'exciter.harmonics': 55, 'exciter.tune': 3500,
        'bigbottom.enable': 'on', 'bigbottom.drive': 40, 'bigbottom.tune': 90,
    },
}
