"""DSP encoder tables: loaded at run time, not shipped with mic-usb-linux.

Seven tables (256 x uint32 each) map an 8-bit control index to the value sent on the wire for the
compressor threshold, attack, release and make-up gain, the Aural Exciter / Big Bottom amount and the
Aural Exciter tune. They are RØDE's own data (from RØDE Central), so this repository does not contain them.

`mic-usb-linux fetch-tables` downloads them once from the podmicusb-doctor project by rumkit
(research/protocol/podmic-dsp-tables.json, CC BY 4.0) into the user cache and checks them against a
SHA-256 of the values. A local copy can be given with MIC_USB_LINUX_TABLES=/path/to/podmic-dsp-tables.json.
"""
import hashlib
import json
import os
import struct
import tempfile
import urllib.request

from .device import PodMicError

NAMES = ('T_thr', 'T_att', 'T_rel', 'T_gain', 'T_hd', 'T_tuneA', 'T_tuneB')
COMMIT = '9dc9d887eb20e17c28c4441cfdf7f76be8741523'
URL = ('https://raw.githubusercontent.com/rumkit/podmicusb-doctor/'
       f'{COMMIT}/research/protocol/podmic-dsp-tables.json')
# SHA-256 over the seven tables, in NAMES order, each packed as 256 little-endian uint32
VALUES_SHA256 = '62e8bc5a3bc0e288da3d7f83921db7ea322a09fbdc9599cb33aa3f64ac9fff2f'


class TablesMissing(PodMicError):
    pass


def cache_path():
    base = os.environ.get('XDG_CACHE_HOME') or os.path.expanduser('~/.cache')
    return os.path.join(base, 'mic-usb-linux', 'podmic-dsp-tables.json')


def parse(data):
    """Validate podmic-dsp-tables.json content; return {name: tuple of 256 ints}."""
    try:
        doc = json.loads(data)
        tables = {}
        digest = hashlib.sha256()
        for name in NAMES:
            values = tuple(int(x, 16) if isinstance(x, str) else int(x) for x in doc['tables'][name]['values'])
            if len(values) != 256:
                raise ValueError(f'{name} has {len(values)} entries')
            digest.update(struct.pack('<256I', *values))
            tables[name] = values
    except (ValueError, KeyError, TypeError, struct.error) as e:
        raise TablesMissing(f'not a valid podmic-dsp-tables.json: {e}') from None
    if digest.hexdigest() != VALUES_SHA256:
        raise TablesMissing('table values do not match the verified RØDE Central 2.2.0 tables')
    return tables


def fetch(url=URL):
    """Download, verify and cache the tables. Returns the cache path."""
    req = urllib.request.Request(url, headers={'User-Agent': 'mic-usb-linux'})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            data = r.read()
    except OSError as e:
        raise TablesMissing(f'download failed: {e}') from None
    parse(data)
    path = cache_path()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path))
    with os.fdopen(fd, 'wb') as f:
        f.write(data)
    os.replace(tmp, path)
    return path


_tables = None


def load():
    global _tables
    if _tables is None:
        path = os.environ.get('MIC_USB_LINUX_TABLES') or cache_path()
        try:
            with open(path, 'rb') as f:
                _tables = parse(f.read())
        except FileNotFoundError:
            raise TablesMissing('DSP tables not found: run "mic-usb-linux fetch-tables" once (see README)') from None
    return _tables


def available():
    try:
        load()
        return True
    except TablesMissing:
        return False


def __getattr__(name):              # tables.T_thr etc., loaded on first use
    if name in NAMES:
        return load()[name]
    raise AttributeError(name)
