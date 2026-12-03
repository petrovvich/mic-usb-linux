"""mic-usb-linux: configure the RØDE PodMic USB onboard processing on Linux (unofficial).

usage:
  mic-usb-linux status [--json]               read every setting (read-only)
  mic-usb-linux get KEY [KEY...]              read selected settings
  mic-usb-linux set KEY VALUE [KEY VALUE...]  write settings, then read them back
  mic-usb-linux preset NAME|FILE.json         apply a preset (built-in: factory, stream)
  mic-usb-linux list                          show all keys with ranges
  mic-usb-linux fetch-tables                  download RØDE's DSP encoder tables once (see README)
Modes work as in RØDE Central: in "basic" the Depth/Sparkle/Punch sliders drive the
Compressor, Noise Gate, Aural Exciter and Big Bottom; in "advanced" every block is set by hand.
Settings are kept by the mic and saved to its flash when it is unplugged.
"""
import json
import sys

from .device import PodMic, PodMicError, SUPPORTED_FW
from . import tables
from .params import PARAMS, BY_KEY, PRESETS, BASIC_KEYS

BLOCKS = ('comp', 'gate', 'exciter', 'bigbottom')

GROUPS = [('Input', ['gain', 'mode', 'hpf', 'mute']),
          ('Basic mode', ['basic.depth', 'basic.sparkle', 'basic.punch']),
          ('Compressor', [k for k in BY_KEY if k.startswith('comp.')]),
          ('Noise gate', [k for k in BY_KEY if k.startswith('gate.')]),
          ('Aural Exciter', [k for k in BY_KEY if k.startswith('exciter.')]),
          ('Big Bottom', [k for k in BY_KEY if k.startswith('bigbottom.')]),
          ('Monitoring', ['monitor', 'monitor.mix'])]


def read_all(mic, keys):
    out = {}
    for k in keys:
        try:
            out[k] = BY_KEY[k].read(mic)
        except PodMicError as e:
            out[k] = e
    return out


def cmd_status(mic, as_json):
    values = read_all(mic, [p.key for p in PARAMS])
    if as_json:
        print(json.dumps({k: (None if isinstance(v, Exception) else v) for k, v in values.items()}, indent=2))
        return
    print(f'device {mic.path}')
    for title, keys in GROUPS:
        print(f'\n{title}')
        for k in keys:
            v = values[k]
            shown = f'error: {v}' if isinstance(v, Exception) else BY_KEY[k].show(v)
            print(f'  {k:<20} {shown}')


def apply(mic, pairs):
    """pairs: list of (key, raw value). Validates everything first, then writes and reads back."""
    parsed = []
    for key, raw in pairs:
        if key not in BY_KEY:
            raise SystemExit(f'unknown key {key!r}; see "mic-usb-linux list"')
        parsed.append((BY_KEY[key], BY_KEY[key].parse(raw)))
    mode = BY_KEY['mode'].read(mic)
    for p, v in parsed:
        p.write(mic, v)
        if p.key == 'mode':
            mode = v
        print(f'  {p.key:<20} -> {p.show(p.read(mic))}')
        if mode == 'basic' and p.key.split('.')[0] in BLOCKS:
            print(f'  note: mode is basic, the next Basic slider change will override {p.key}')
        elif mode != 'basic' and p.key in BASIC_KEYS:
            print(f'  note: mode is {mode}, the slider is stored and applied when you switch to basic')


def check_firmware(mic, force):
    if mic.firmware != SUPPORTED_FW and not force:
        raise SystemExit(f'device version {mic.firmware_str} is not the verified 1.1.9; refusing to write '
                         '(use --force at your own risk)')


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    force = '--force' in argv
    as_json = '--json' in argv
    argv = [a for a in argv if a not in ('--force', '--json')]
    if not argv or argv[0] in ('-h', '--help', 'help'):
        print(__doc__.strip())
        return
    cmd, args = argv[0], argv[1:]

    if cmd == 'fetch-tables':
        try:
            print(f'tables verified and saved to {tables.fetch()}')
        except PodMicError as e:
            raise SystemExit(f'error: {e}')
        return
    if cmd == 'list':
        for p in PARAMS:
            rng = ('on|off' if p.kind == 'bool' else '|'.join(p.choices) if p.kind == 'choice'
                   else f'{p.lo:g}..{p.hi:g} {p.unit}'.strip())
            print(f'{p.key:<20} {rng:<18} {p.desc}')
        return

    if not tables.available():
        print('note: DSP tables missing, compressor and exciter values are unavailable; '
              'run "mic-usb-linux fetch-tables"', file=sys.stderr)

    try:
        with PodMic() as mic:
            if cmd == 'status':
                cmd_status(mic, as_json)
            elif cmd == 'get':
                for k, v in read_all(mic, args).items():
                    print(f'{k:<20} {v if isinstance(v, Exception) else BY_KEY[k].show(v)}')
            elif cmd == 'set':
                if not args or len(args) % 2:
                    raise SystemExit('usage: mic-usb-linux set KEY VALUE [KEY VALUE...]')
                check_firmware(mic, force)
                apply(mic, list(zip(args[::2], args[1::2])))
            elif cmd == 'preset':
                if len(args) != 1:
                    raise SystemExit('usage: mic-usb-linux preset NAME|FILE.json')
                if args[0] in PRESETS:
                    preset = PRESETS[args[0]]
                else:
                    with open(args[0]) as f:
                        preset = json.load(f)
                check_firmware(mic, force)
                apply(mic, list(preset.items()))
            else:
                raise SystemExit(f'unknown command {cmd!r}; try "mic-usb-linux --help"')
    except PodMicError as e:
        raise SystemExit(f'error: {e}')
    except ValueError as e:
        raise SystemExit(f'error: {e}')


if __name__ == '__main__':
    main()
