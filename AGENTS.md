# mic-usb-linux: rules for agents and contributors

Unofficial Linux utility to configure the onboard processing of the RØDE PodMic USB microphone (the
`mic-usb-linux` command and the `mic-usb-linux-gui` GTK window). Device, installation and usage: [README.md](README.md).
Protocol description: the [podmicusb-doctor](https://github.com/rumkit/podmicusb-doctor) project,
`research/protocol/podmic-usb-hid-spec.md` and `PARAMETER-MATRIX.md`.

## Language

* Everything in the repository is in English: code, identifiers, comments, README, documentation, commit messages
  and pull requests.

## Repository, branches, commits

* github.com `petrovvich/mic-usb-linux`, a single release branch: `main`.
* Every change goes to its own branch from `main`: `feat/<words>`, `fix/<words>`, `docs/<words>` (lowercase, words
  joined by hyphens). It reaches `main` through a squash-merged pull request; the branch is deleted after the merge.
  Run `git pull` on `main` before starting.
* Push, open pull requests and merge only when the maintainer asks for it.
* Push rejected because of new commits: `git pull --rebase`, then `git push` again. On a conflict, overwrite nothing
  and tell the maintainer. Do not rewrite the history of published branches.
* Commits follow [Conventional Commits](https://www.conventionalcommits.org/en/v1.0.0/): `<type>(<scope>): <description>`.
  * Type: `feat`, `fix`, `refactor`, `style` (formatting only), `build` (`pyproject.toml`, packaging), `docs`,
    `chore` (`AGENTS.md`, `.gitignore`).
  * Scope: `cli`, `gui`, `device`, `params`, `presets`, `tables`, `udev`, `packaging`, `tools`.
  * Description: lowercase first letter, no trailing period, at most 72 characters. Example:
    `feat(gui): follow the mute button`.
* No service lines (`Co-Authored-By`, `Claude-Session`, session links).

## Protocol and microphone safety

* Only Report `0x04` (DSP block parameters) and Report `0x08` (single parameters) are sent to the microphone, plus
  the input gain through ALSA (`Mic Capture Volume`). Do not implement Report `0x02` (service commands: bootloader,
  test mode, codec registers), firmware update or firmware restore.
* The firmware does not range-check DSP values: every value is checked against its range before it is sent
  (`Param.parse`); the ranges are those of RØDE Central (spec, section 6.1).
* Writing is allowed only on the verified device version (`SUPPORTED_FW`); otherwise read only, or `--force`.
  Add a new version only after reading and writing have been checked on that version.
* A new parameter or encoding needs a source in the spec; say in a code comment what was verified on a device and
  what was not.
* Basic mode follows RØDE Central (spec, section 9): the Depth/Sparkle/Punch sliders write the block parameters,
  and switching to Basic re-applies the sliders. Change the formulas only together with the spec.

## RØDE data and trademarks

* The repository contains no data from RØDE software: no encoder tables, firmware fragments, DLLs or screenshots of
  RØDE Central. The tables are only downloaded at run time (`mic-usb-linux fetch-tables`, `mic_usb_linux/tables.py`)
  from a pinned podmicusb-doctor commit and checked against a SHA-256.
* RØDE, PodMic, APHEX, Aural Exciter and Big Bottom are trademarks of their owners. They do not appear in the
  program name, window title, menu entry or command output. They are mentioned only in the README (which device is
  supported, the no-affiliation notice, the trademark line) and in code comments. Do not use logos.

## Personal data

* Nothing personal enters the repository: home directory paths, names, email addresses, serial numbers,
  `/dev/hidraw*` numbers or snapshots of a particular microphone's settings. Check with `git grep` before committing.

## Checks

After every change:

```bash
python3 -m py_compile mic_usb_linux/*.py tools/*.py
python3 -m mic_usb_linux list
python3 -m mic_usb_linux status            # read only
```

A change that writes to the microphone (parameters, presets, modes, the window) is checked on a connected mic:

1. Save the current state: `python3 -m mic_usb_linux status --json > before.json` (outside the repository).
2. Check the write and read it back.
3. Restore the state: remove `processing` and `advanced` from `before.json`, put `mode` first, apply
   `preset before.json` and compare `status --json` with the original.
4. Writing back what was read must change nothing: apply `preset` from a fresh `status --json` twice; the results
   are identical.

Opening the window only reads the mic: after opening and closing it without touching anything, `status --json` is
unchanged. There are no automated tests yet.
