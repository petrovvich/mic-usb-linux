"""Low-level access to the RØDE PodMic USB vendor HID interface through Linux hidraw.

Only two request types are ever sent: Report 0x04 (DSP block parameters) and Report 0x08 (single
parameters). Service commands (Report 0x02: bootloader, test mode, codec registers) are deliberately
not implemented.
"""
import glob
import os
import re
import select
import subprocess

VID, PID = 0x19F7, 0x004A
SUPPORTED_FW = 0x0119            # protocol verified against firmware 1.1.9

REPORT_DSP, REPLY_DSP, LEN_DSP = 0x04, 0x03, 29
REPORT_PARAM, REPLY_PARAM, LEN_PARAM = 0x08, 0x07, 28

OP_DSP_SET, OP_DSP_GET = 0x02, 0x03
OP_PARAM_SET, OP_PARAM_GET = 0x00, 0x01

STATUS = {0x41: 'OK', 0x45: 'out of range', 0x4E: 'unknown parameter / bad value'}


class PodMicError(Exception):
    pass


def find_hidraw():
    """Return (/dev/hidrawN, firmware bcd) for the first PodMic USB found."""
    want = f'HID_ID=0003:{VID:08X}:{PID:08X}'
    for node in sorted(glob.glob('/sys/class/hidraw/hidraw*')):
        try:
            with open(f'{node}/device/uevent') as f:
                if want not in f.read().upper():
                    continue
        except OSError:
            continue
        fw = None
        # hidrawN/device -> HID device -> USB interface -> USB device (has bcdDevice)
        usb_dev = os.path.realpath(f'{node}/device/../..')
        try:
            with open(f'{usb_dev}/bcdDevice') as f:
                fw = int(f.read().strip(), 16)
        except (OSError, ValueError):
            pass
        return '/dev/' + os.path.basename(node), fw
    raise PodMicError(f'USB microphone {VID:04x}:{PID:04x} not found (is it plugged in?)')


class PodMic:
    def __init__(self, path=None, timeout=1.0):
        if path is None:
            path, self.firmware = find_hidraw()
        else:
            self.firmware = None
        self.path = path
        self.timeout = timeout
        try:
            self.fd = os.open(path, os.O_RDWR)
        except PermissionError:
            raise PodMicError(f'no permission for {path}: install the udev rule (see README)') from None
        self._drain()

    def close(self):
        os.close(self.fd)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    @property
    def firmware_str(self):
        if self.firmware is None:
            return 'unknown'
        return '.'.join(str((self.firmware >> s) & 0xF) for s in (8, 4, 0))

    def _drain(self):
        while select.select([self.fd], [], [], 0)[0]:
            os.read(self.fd, 64)

    def _transact(self, report, length, content, reply_id):
        buf = bytes([report]) + bytes(content)
        if len(buf) > length:
            raise ValueError('request too long')
        buf += bytes(length - len(buf))
        self._drain()
        os.write(self.fd, buf)
        echo = content[0]
        while True:
            r, _, _ = select.select([self.fd], [], [], self.timeout)
            if not r:
                raise PodMicError(f'no reply to report 0x{report:02X} {bytes(content[:3]).hex(" ")}')
            data = os.read(self.fd, 64)
            # reply layout: [reply_id, echo, status, value...]
            if len(data) >= 3 and data[0] == reply_id and data[1] == echo:
                status = data[2]
                if status != 0x41:
                    raise PodMicError(f'device answered {STATUS.get(status, hex(status))} '
                                      f'to {bytes(content[:3]).hex(" ")}')
                return data[3:]

    # Report 0x04: [target, op, subfield, value...]
    def dsp_get(self, target, sub):
        return self._transact(REPORT_DSP, LEN_DSP, [target, OP_DSP_GET, sub], REPLY_DSP)

    def dsp_set(self, target, sub, value: bytes):
        return self._transact(REPORT_DSP, LEN_DSP, [target, OP_DSP_SET, sub, *value], REPLY_DSP)

    # Report 0x08: [param, op, value_or_index, extra...]
    def param_get(self, param, index=None):
        content = [param, OP_PARAM_GET] + ([index] if index is not None else [])
        return self._transact(REPORT_PARAM, LEN_PARAM, content, REPLY_PARAM)

    def param_set(self, param, *values):
        return self._transact(REPORT_PARAM, LEN_PARAM, [param, OP_PARAM_SET, *values], REPLY_PARAM)


# ---------- input gain: standard USB Audio volume, through ALSA ----------
GAIN_MIN, GAIN_MAX = 22, 63        # dB, one step per dB
GAIN_CTL = "name='Mic Capture Volume'"


def alsa_card():
    for path in glob.glob('/proc/asound/card*/usbid'):
        with open(path) as f:
            if f.read().strip().lower() == f'{VID:04x}:{PID:04x}':
                return re.search(r'card(\d+)', path).group(1)
    raise PodMicError('ALSA card of the microphone not found')


def gain_get():
    out = subprocess.run(['amixer', '-c', alsa_card(), 'cget', GAIN_CTL],
                         capture_output=True, text=True, check=True).stdout
    raw = int(re.search(r': values=(\d+)', out).group(1))
    return GAIN_MIN + raw


def gain_set(db):
    db = int(round(db))
    if not GAIN_MIN <= db <= GAIN_MAX:
        raise ValueError(f'gain must be {GAIN_MIN}..{GAIN_MAX} dB')
    subprocess.run(['amixer', '-q', '-c', alsa_card(), 'cset', GAIN_CTL, str(db - GAIN_MIN)], check=True)
