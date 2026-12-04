# mic-usb-linux: RØDE PodMic USB control for Linux

Unofficial command-line tool and small GTK window to configure the onboard processing of the **RØDE PodMic USB** on Linux,
where RØDE Central is not available: high-pass filter, noise gate, compressor, APHEX® Aural Exciter™ and
Big Bottom™, Basic-mode sliders, direct monitoring and input gain.

Settings live in the microphone itself. They are saved to its flash when it loses power (unplug or
computer shutdown), so they also apply on other computers and in any software.

> Not affiliated with or endorsed by RØDE. Use at your own risk. The protocol was verified only against
> firmware **1.1.9**; the tool refuses to write to other versions unless `--force` is given.

## Requirements

- Linux with hidraw (any modern kernel), Python 3.8+ with venv (`python3-venv` on Debian/Ubuntu)
- for the window: GTK 3 with PyGObject (`python3-gi`, `gir1.2-gtk-3.0` on Debian/Ubuntu)
- `amixer` (alsa-utils) for the input gain
- optional: `numpy` and `parecord` for `tools/measure.py`

## Install

```sh
git clone https://github.com/petrovvich/mic-usb-linux.git
cd mic-usb-linux
./install.sh
```

The script installs for the current user and asks for `sudo` only to add the udev rule. It:

1. adds `udev/70-rode-podmic-usb.rules`, which lets the logged-in user talk to the mic's control interface
   (skipped when it is already installed; unplug and replug the mic once afterwards);
2. creates a virtual environment in `~/.local/share/mic-usb-linux/venv` and installs the package there; the
   environment uses the system PyGObject, so the window needs nothing extra;
3. links the commands `mic-usb-linux` and `mic-usb-linux-gui` into `~/.local/bin`;
4. adds the window to the application menu;
5. downloads RØDE's DSP encoder tables once (not shipped, see [DSP tables](#dsp-tables)).

Run it again after `git pull` to update. Options: `--no-tables` skips step 5, `--uninstall` removes everything
the script installed (the settings stay in the microphone).

Without installing, from the checkout: `python3 -m mic_usb_linux status`, `python3 -m mic_usb_linux.gui`.

## The window

<img src="docs/screenshot.png" alt="mic-usb-linux-gui in Advanced mode" width="420">

`mic_usb_linux.gui` follows RØDE Central's page for this mic: input gain, mute, monitoring and high-pass filter on
top, then **Off / Basic / Advanced**. Basic shows Depth, Sparkle and Punch; Advanced shows the Compressor,
Noise Gate, Aural Exciter and Big Bottom, each with its own switch. It reads everything from the mic when
it opens, writes a value when a slider is released (only if it changed) and follows the mute button.
There is no save button: the mic keeps what it is sent.

## Usage

```sh
mic-usb-linux status              # read everything (read-only)
mic-usb-linux list                # all keys with ranges
mic-usb-linux get gate.threshold hpf
mic-usb-linux set mode advanced gate.enable on gate.threshold -48
mic-usb-linux set mode basic basic.punch 60
mic-usb-linux preset stream       # spoken-word preset (see mic_usb_linux/params.py)
mic-usb-linux preset factory      # firmware 1.1.9 factory defaults
mic-usb-linux preset my.json      # {"key": value, ...}
```

Every write is read back from the device and printed. Values are range-checked before sending, because
the firmware itself does not validate DSP values.

Keys: `gain`, `mode`, `hpf`, `mute`, `basic.depth|sparkle|punch`,
`comp.enable|threshold|ratio|attack|release|gain`,
`gate.enable|threshold|attack|hold|release|range|hysteresis`, `exciter.enable|harmonics|tune`,
`bigbottom.enable|drive|tune`, `monitor`, `monitor.mix`.

### DSP tables

Compressor threshold, attack, release and gain, the Aural Exciter / Big Bottom amount and the Exciter tune
are sent as values from seven lookup tables in RØDE Central. They are RØDE's data, hand-tuned rather than
computed by a formula, so this repository does not include them. `mic-usb-linux fetch-tables` downloads them once
from the podmicusb-doctor project (pinned commit, CC BY 4.0) into `~/.cache/mic-usb-linux/` and checks them against
a SHA-256 of the values; the window offers the same download on first start. To use your own copy, set
`MIC_USB_LINUX_TABLES=/path/to/podmic-dsp-tables.json`. Without the tables everything else still works.

### Modes, as in RØDE Central

- `mode off`: processing bypassed.
- `mode basic`: the firmware only stores the three sliders. Like Central, this tool writes the blocks
  behind them after each slider change: Depth sets Big Bottom drive to 0.9·Depth, Sparkle sets Aural
  Exciter harmonics to 0.9·Sparkle, Punch (p = Punch/100) sets compressor threshold −14−16p dB and make-up
  gain 3p dB, noise gate threshold 10p−45 dB and range −13p dB, and turns those blocks on. Switching back
  to Basic re-applies the stored sliders, so hand-made block settings are replaced.
- `mode advanced`: every block is set by hand; slider changes are only stored.

`processing` and `advanced` remain as low-level keys for the two firmware flags behind `mode`.

### Measuring

`tools/measure.py SECONDS [label]` records from the mic and prints the noise floor and band levels of the
quietest 30 % of the recording, which makes before/after comparisons possible in a room that is not silent.

## What is not implemented (on purpose)

Service commands (bootloader, factory-test mode, direct codec register access), firmware upload, the raw
biquad slots and the undocumented accumulators. Only the DSP-parameter and single-parameter reports are sent.

## Credits

The USB/HID protocol used here is documented by the reverse-engineering work of the
[podmicusb-doctor](https://github.com/rumkit/podmicusb-doctor) project by rumkit
(`research/protocol/podmic-usb-hid-spec.md`, CC BY 4.0); this code is an independent implementation of
that description. The encoder tables are downloaded from the same project at run time
(`research/protocol/podmic-dsp-tables.json`) and are not part of this repository.

RØDE, PodMic, APHEX, Aural Exciter and Big Bottom are trademarks of their respective owners.

## License

MIT. The repository contains no data from RØDE software.
