# Development

## Source layout

| Path | What |
|---|---|
| `startup/startup_a36.S`, `link.ld` | vector table, reset (masks IRQs, VTOR = 0x08000400), memory: 63 KB flash, RAM up to the stack at 0x20003E48 |
| `src/main.c` | init order, main loop (10 ms tick for keys, power switch, UI), image markers |
| `src/version.h` | `FW_VERSION` |
| `drivers/` | BK4819 (SPI, RX / TX / tones / FSK modem / interrupts), LCD, keypad, SPI flash (writes limited to 0x110000–0x1EFFFF), ADC |
| `src/board.c` | GPIO, RF path switching, LEDs, speaker users, power switch |
| `src/radio.c` | receive: tuning, calibrated squelch, audio, monitor, search |
| `src/watch.c`, `src/scan.c` | dual watch, channel (and unused VFO) scan |
| `src/tx.c` | transmit: allowed ranges, PA calibration, key-up / key-down |
| `src/msg.c`, `src/pocsag.c` | data modes ([data-modes.md](data-modes.md)) |
| `src/morse.c`, `src/tune.c` | Morse code and tunes: tones keyed on the transmitter (tunes also on the speaker) |
| `src/ui.c` | every screen, keys, menu, settings record |
| `src/voice.c` | sound pack player (TMR1 PWM, IMA ADPCM) |
| `src/splash.c` | boot splash player |
| `src/settings.c` | settings logs in flash |
| `src/progmode.c`, `src/shell.c`, `src/debug.c` | serial: program mode, shell, interrupt-driven RX buffer ([serial-interface.md](serial-interface.md)) |
| `gfx/` | text, icons and fonts (bitmap X11 fonts; anti-aliased DejaVu digits) |
| `lib/gd32f3x0/` | vendored GigaDevice library (clocks, GPIO, SPI, ADC only; see hardware.md) |
| `tests/bare_*.S` | the first bare-metal images used to find out how the bootloader starts firmware |

## Building

```bash
make            # build/a36se-fw.elf / .bin / .kdhx; fails if the image passes 63 KB
make flash      # talkpod-firmware flash --yes build/a36se-fw.kdhx
```

`arm-none-eabi-gcc` with newlib nano, `-Os`, sections garbage-collected. Space used: about 60.1 KB of
63 KB flash at 1.37 (43 KB at 1.0); 6.7 KB of RAM static, plus a 1.5 KB stack reserve. The largest C library
functions are avoided (newlib's `strcmp` alone is 730 bytes).

## Emulator

`tools/emu.py` runs the firmware in Unicorn (`pip install -r tools/requirements-emu.txt` into a
venv) with models of the peripherals that matter:
- LCD (written to a PNG);
- keys, with a script of presses;
- BK4819 registers, with signals on chosen frequencies, scheduled register values, FSK packets
  delivered to the FIFO, and FSK sends that take their real time;
- SPI flash (a 2 MB image; program / erase; can be saved);
- ADC;
- the DWT cycle counter;
- the bootloader's board tag.

```bash
.venv/bin/python tools/emu.py build/a36se-fw.elf --flash FLASH.bin --ms 4000 \
    --keys 1500:MENU:80,2000:PTT:1500 --bk --pins PC15,PA13 --png out.png
```

`--keys START:KEY:MS,...` (keys as `key_name()` spells them), `--bk` logs every BK4819 access with
cycle stamps, `--pins` logs output changes among them. Also:
- `--signal-at FREQ_10HZ`
- `--bkreg-at MS:REG=VAL`
- `--fsk-rx MS:HEX`
- `--fsk-rx-open MS:HEX` (the sync, then a FIFO flag per word and no "packet complete", as the chip does on air)
- `--flash-out FILE`
- `--voice` (lists the sounds played with their PWM swing, by running the timer interrupt)
- `--stack` (the deepest stack use seen; slows the run down)
- `--bkirq MS:FLAGS` (a BK4819 interrupt: REG_0C bit 0, then REG_02 reads FLAGS once; 0x0400 a squelch tail)
- `--hwver 02`

Time is simulated (about 48 MHz at two cycles per instruction), so timings are approximate.

Helpers:
- `tools/pocsag_emu.py`: `rx RIC TEXT [numeric]` makes a capture; `tx LOG` decodes a sent page from
  the FIFO writes.
- `tools/splash.py GIF --image IN OUT` puts a splash into a flash image.
- `tools/midi2tune.py FILE.mid info | tune | wav`: a MIDI recording's melody (and a second voice, e.g. the
  bass) as notes for `src/tune.c`, and a WAV of how the radio will play it. It reads only notes and tempo.
- `tools/stock_emu.py`: drives program mode through the emulator as CHIRP does, on a flash image, and
  checks the result by stock's rules. `emu.py --serial-in` / `--serial-out` carry the bytes.
- `tools/roll.py`: the rolling scrambler's reference path. `cfg` puts a key and rolling channels into
  a flash image, `burst` makes an `--fsk-rx` capture, and `check LOG KEY` compares the REG_71 writes of
  a run against the path.

## Other tools

| Tool | |
|---|---|
| `tools/flash_backup.py` | 2 MB flash backup over the shell (`X`), CRC-checked, about 6.5 min |
| `tools/soundpack.py BACKUP` | builds the ten-sound pack from the backup's stock prompts and writes it (erases 0x110000–0x191FFF) |
| `tools/extract_voice.py BACKUP` | all stock voice prompts as WAV files |
| `make host-test` | `src/sent.c` compiled for the PC and run against a simulated SPI flash (`tests/host/test_sent.c`) |
| `tools/stock_set.py IN OUT NAME=VALUE ...` | a flash image with stock settings changed (names from `src/stock.h`), e.g. `ste=1 sql=0`; put OUT under `build/` |
| `tools/voice_flash.py BACKUP OUT` | a flash image for `emu.py --voice`: the test image with the sound pack in it (put OUT under `build/`) |
| `tools/splash.py` | boot splash: convert, upload, preview, remove ([serial-interface.md](serial-interface.md#boot-splash)) |
| `tools/re/call_stock.py` | calls one function of a decrypted stock image in Unicorn and logs its BK4819 / GPIO activity ([stock-firmware.md](stock-firmware.md)) |
| `tools/re/stockdis.py` | disassembly helper for the stock image; `--all > build/stock.dis` disassembles all of it |
| `tools/screens.sh` | renders the README's picture, `docs/ui/screens.png`, from the build in the emulator |
| `tools/midi2tune.py`, `tools/bk2wav.py` | a MIDI file's melody as a tune; what a tune played in the emulator, as a WAV and checked against its data |
| `tools/mockup.py`, `tools/mkfont.py`, `tools/mkaafont.py` | the first UI design sketches, bitmap and anti-aliased font tables |
| `tools/encrypt.c` | `.kdhx` scrambling |

The stock firmware image, flash backups and extracted prompts are vendor data and per-radio data.
They are not in this repository (`.gitignore`): make your own from your radio.

## What has been checked where

Every release is tested on the radio by its owner. The second column says what was also measured with
instruments or checked in the emulator.

| Feature | Measured / emulator |
|---|---|
| Display, keys, backlight, power switch | |
| FM receive and audio, squelch, monitor | test signal in a shielded enclosure |
| AM receive, SSB receive | registers; SSB refuses PTT |
| Search, channel scan, dual watch | |
| Settings across power-off; settings in the window (1.13) | records from `tsf_settings.py` applied in the emulator |
| Sounds | `emu.py --voice` |
| FM transmit, power levels, blocked ranges | voice heard on another radio (1.11); the ranges in the emulator |
| TX time-out | emulator |
| UV-K5 messages | send, receive, receipts in the emulator |
| POCSAG pager | with a HackRF: the radio's pages decoded by multimon-ng, a HackRF's pages received (1.28–1.30) |
| Morse | every element and gap to the millisecond in the emulator |
| Tunes | every note of both voices, the pitch along each glide, and the on-air lead and tail, in the emulator (`tools/bk2wav.py --check`, 1.37) |
| Scrambler, fixed (UV-K5 types) | heard on another radio (types 1, 2): weak |
| Rolling scrambler | heard on another radio (without the key); burst and glide against `tools/roll.py` |
| Menu categories, A/B panels | emulator (1.34) |
| Shell control (`k`, `K`, `T`, `h`) | drove the radio for the pager tests (1.27) |
| Boot splash upload, `i` / `G` | playback in the emulator |

## Known issues and ideas

- **480 MHz spur:** the 48 MHz MCU clock's 10th harmonic. Switching to 108 MHz as stock does would
  move it, and give more headroom.
- **Scrambler:** works on air (1.11), but plain inversion leaves words partly understandable. It is
  the UV-K5's method (REG_31 bit 1, REG_71); stock has no voice scrambler.
- **Still to come from stock:** Remote Scan (unknown), DTMF side tone, tone scanning.
- **Channels:** not editable on the radio, and program mode has no channel read/write.
- **On-air checks:** messages with a UV-K5. POCSAG was checked with a HackRF and multimon-ng (1.28-1.30).
- **VFO scan:** exists in `src/scan.c` but is not offered: it skipped past signals in testing and
  was set aside in favour of the channel scan.
- **No restore tool** for writing a full flash backup back.
