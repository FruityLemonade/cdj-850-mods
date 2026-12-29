# CDJ USB FLAC mod

Opt-in native USB FLAC playback for CDJ-850 v1.13 and CDJ-350 v1.14. It supports stereo native FLAC at 16 or 24 bits and 44.1 or 48 kHz, with a known sample count and blocks up to 4608 frames. On the CDJ-850 in a build that also has [`hires`](../hires/README.md), it plays 88.2 and 96 kHz too ([below](#882-and-96-khz)). It uses the stock transport and DSP:

- The virtual WAV it hands the firmware carries the stream's sample rate. A 48 kHz track goes through the stock resampler (`pcm_rate_copy` and `pcm_resample_cubic`, a 4-point cubic on MAIN), as a 48 kHz WAV does; the DSP plays 44.1 kHz only.
- The virtual WAV is always 16-bit. 24-bit samples are cut to their top 16 bits, which is exactly what the stock reader does with a 24-bit WAV (`wav_decode_block`, `0x0C058FF2`): no dither, and nothing past 16 bits reaches the DSP either way.

At 48 kHz the decoder delivers about 9% more frames per second of track, and MAIN also runs the resampler, as it does for a 48 kHz WAV. The same decoder handles 16-bit and 24-bit streams.

## 88.2 and 96 kHz

CDJ-850 only, and only with `hires` in the build (the patcher's development build). **A 96 kHz/24-bit FLAC has played on a real CDJ-850** (29 December 2026), with a noticeably shorter buffer that filled more slowly than at 44.1 kHz ([why](#why-the-buffer-is-shorter)). Dropouts were not counted. 88.2 kHz works on a real CDJ-850 at 16 and 24 bit (reported the same day). 96 kHz/16-bit FLAC has run in the emulator only. Without `hires`, and on the CDJ-350, such a file is refused as before (Not Loaded) and the deck stays usable: `FLAC_HIGH_RATES` in each model's `flac_stock.h` is a weak reference to the `hires` rate gate, or 0.

- The virtual WAV carries the high rate and 16 bits, so it goes through the `hires` gate and halfband filter like a 96/88.2 kHz 16-bit WAV.
- Blocks up to 16384 frames, the FLAC streamable subset's limit above 48 kHz. `ffmpeg` writes 8192 at these rates, `flac` 4096. The largest needs 135 KB of the 256 KB arena and leaves room for about 3,600 seek points.
- Seek tables are not used at these rates. With one, dr_flac fell back to reading every frame from the last seek point, up to 10 s of audio. Its binary search reads 7 clusters of 32 KB per landing on average instead of 28 (host count, 240 s of 96 kHz/24-bit noise, landings 7.57 s apart). At 44.1 and 48 kHz nothing was changed.
- Tracks above 48 kHz (WAV and AIFF as well) are read ahead in aligned 32 KB blocks once they play in sequence. This saves USB commands on sticks with small clusters; with 32 KB clusters stock already reads that way ([modding reference](../../docs/cdj850-modding.md), section 4b.13).

Emulator results, patcher development build, 18 s tracks: 96 kHz/24-bit, 96 kHz/16-bit and 88.2 kHz/24-bit FLAC (`ffmpeg`, 8192-frame blocks) load with the BPM detected, and all 1,350 sectors of the track in the PCM ring equal those of the same track as WAV. A loop, reverse, track search and jog run made no failed read. The cache model reported no coherency findings. The normal build shows Not Loaded, then loads the next track.

**CPU and dropouts (estimates).** In the SH7263 cache model with the usual guessed penalties, decoding a noisy 96 kHz/24-bit FLAC takes about 12 % of the 200 MHz core, twice the 48 kHz figure (6 %). The filter, resampler and WAV path add 5-8 %. The runs in [issue 24](https://github.com/FruityLemonade/cdj-850-mods/issues/24) roughly fit "USB time at 576 KB/s plus CPU time must stay under 100 %":

| Track | USB | USB + CPU |
|---|---|---|
| 96 kHz/16-bit WAV (played clean) | 384 KB/s | about 80 % |
| 88.2 kHz/24-bit WAV, current development build | 529 KB/s | about 98 %, borderline |
| 96 kHz/24-bit WAV, current development build | 576 KB/s | about 108 %, expect dropouts |
| 96 kHz/16-bit FLAC, 1,500-2,000 kbit/s | 190-250 KB/s | 50-65 % |
| 96 kHz/24-bit FLAC, 2,400-3,300 kbit/s | 300-410 KB/s | 70-90 % |

By this estimate dropouts start near 3,700 kbit/s. It rests on one deck and one stick, and only a deck can confirm it.

### Why the buffer is shorter

The buffer is not smaller at 96 kHz. It holds decoded 44.1 kHz/16-bit audio, so it has room for the same number of seconds whatever the file is. In the emulator, whose stick is about ten times faster than a real one, every format filled it to the same 16 s (75 s of noise, development build):

| Track | File data for 16 s | Most audio buffered | First fill (about 15 s of audio) |
|---|---|---|---|
| 44.1 kHz/16-bit WAV | 2.8 MB | 15.9 s | about 0.35 s |
| 48 kHz/24-bit WAV | 4.6 MB | 15.9 s | about 0.9 s |
| 88.2 kHz/24-bit WAV | 8.5 MB | 16.0 s | about 0.8 s |
| 96 kHz/16-bit WAV | 6.1 MB | 15.9 s | about 1.2 s |
| 96 kHz/24-bit WAV | 9.2 MB | 16.0 s | about 1.2 s |

On a deck the stick sets the pace. Reading and decoding take turns on one task, so their times add up, and the buffer grows only by what is left over after playback. A 96 kHz/24-bit WAV needs 3.3 times the data of a 44.1 kHz/16-bit one. By the table further up that takes about as long to load as to play, so the buffer hardly grows. A FLAC of the same audio leaves 10-30 % to spare and fills slowly.

## Build and run

Enable **USB FLAC playback** in the launcher setup. Load and seek through supported FLAC tracks as you would other USB tracks.

To build an update or a QEMU flash image, run the commands below from the repository root. The build uses the shared CDJ-850 payload (`mods/payloadbuild.py`, toolchain in `tools/sh-elf` or `$CDJ850_SH_ELF`) and links it for the selected mods. Start with stock firmware.

```sh
# an update file (labelled 0.13, like every mod build) with FLAC alone or with other mods
python3 mods/patch_update.py --model cdj850 C850MAIN.UPD build/C850MAIN.UPD flac
python3 mods/patch_update.py --model cdj850 C850MAIN.UPD build/C850MAIN.UPD \
  auto_standby bpm999 bpm_decimals quant_loops loop_resize hot_cues tempo_wide flac
# a QEMU flash image (patch_main takes the registry names: flac flac_header flac_pcm
# flac_size flac_size2 flac_file_close flac_audio_open flac_audio_open2)
python3 mods/patch_main.py --model cdj850 --flash extract/cdj850/flash_cdj850.bin \
  mods/flac/build/flac.flash flac flac_header flac_pcm flac_size flac_size2 flac_file_close \
  flac_audio_open flac_audio_open2
```

For the CDJ-350, use the original v1.14 update and the CDJ-350 model:

```sh
mkdir -p build/cdj350
python3 mods/patch_update.py --model cdj350 C350MAIN.UPD build/cdj350/C350MAIN.UPD flac
python3 mods/validate.py --model cdj350 --stock C350MAIN.UPD build/cdj350/C350MAIN.UPD
python3 mods/patch_main.py --model cdj350 --flash extract/cdj350/flash_cdj350.bin \
  build/cdj350/flac.flash flac flac_header flac_pcm flac_size flac_file_close flac_audio_open flac_audio_open2
python3 mods/payloadbuild.py --model cdj350 build/cdj350/payload.bin flac
```

The CDJ-350 uses one file-size pool word for both calls. Its hooks and loader
are documented in [the CDJ-350 firmware notes](../../docs/cdj350.md#usb-flac-playback).
Tested on a real CDJ-350.

## Verification

`make -C mods/flac/cdj850 test` checks bit-exact PCM in the WAV's byte order (LPC orders up to 32 from `--lax -l 32`, wasted bits, all four stereo decorrelations), sample-accurate reads with and without seek tables, final-sector padding at 16 and 24 bits and at 44.1, 48, 88.2 and 96 kHz, and rejection of other rates, of oversized blocks and, as without `hires`, of 88.2 and 96 kHz (host build of `payload/decoder.c`, which runs the C predictor; the SH-2A `mac.l` path is checked by the QEMU folder probe below, and at 48, 88.2 and 96 kHz by `tests/test_cdj850_flac_hires.py`, which runs the compiled payload in the interpreter, read-ahead included). `pytest tests/test_cdj850_flac_patch.py` checks the signatures, the eight gated writes, the moved classifier entry, the private stack, the boot-critical closure and that no FPU code reaches the payload; `tests/test_cdj850_service_gate.py` runs the gates.

Use the repository Python environment with `pyfatfs` and the bundled `baken` tool for the end-to-end QEMU probes.

```sh
.venv/bin/python mods/flac/make_fixture.py --repo . --out mods/flac/build/fixture
# the payload map of the flash's mods (here FLAC alone), for the diagnostics address
python3 mods/payloadbuild.py --model cdj850 mods/flac/build/payload.bin flac
for recipe in folder export; do
  python3 mods/flac/probe.py --qemu qemu-build-eb/qemu-system-sh4eb \
    --flash mods/flac/build/flac.flash --symbols mods/flac/build/payload.map \
    --usb "mods/flac/build/fixture/$recipe.img" \
    --out "mods/flac/build/$recipe" --recipe "$recipe" --with-info
done
python3 mods/flac/verify_probe.py mods/flac/build/fixture/music/Baseline.wav \
  mods/flac/build/folder mods/flac/build/export
```

The FLAC fixture has no seek table. The folder run compares the entire 18-second track against the PCM ring.

For 48 kHz or 24 bits, build the fixture with `--rate 48000` and/or `--bits 24` (`--rate 88200` and `96000` need the five `hires` patches in the flash as well). The WAV and the FLAC then share that format, and the PCM ring holds resampled or truncated audio rather than the source. So run the stock WAV path too, and check that the FLAC ring holds the WAV ring's audio byte for byte:

```sh
.venv/bin/python mods/flac/make_fixture.py --repo . --out mods/flac/build/fixture48 --rate 48000 --bits 24
for recipe in folder folder-wav export; do
  img=$recipe; [ $recipe = folder-wav ] && img=folder
  python3 mods/flac/probe.py --qemu qemu-build-eb/qemu-system-sh4eb \
    --flash mods/flac/build/flac.flash --symbols mods/flac/build/payload.map \
    --usb "mods/flac/build/fixture48/$img.img" \
    --out "mods/flac/build/48-$recipe" --recipe "$recipe" --with-info
done
python3 mods/flac/verify_probe.py mods/flac/build/fixture48/music/Baseline.wav \
  mods/flac/build/48-folder mods/flac/build/48-export --wav-run mods/flac/build/48-folder-wav
```

The legacy export run checks WAV and FLAC loading, waveform and memory markers, the 8-second cue, a two-beat loop wrap, reverse motion, jog inputs, and the Master Tempo indicator.

The plain folder browser lists the FLAC filename. The loaded title is blank with the current fixture. Legacy library entries supply title and artist. Cue persistence still needs testing.

To repeat the CDJ-350 check, use `--model cdj350` on both `probe.py` and
`verify_probe.py`, and use the CDJ-350 flash and payload map. Use `--timeout 300`
on slower hosts. The probes check the full 18-second PCM, the playback
time readout, the rekordbox title and artist, and a search seek. The
24-bit/48 kHz run compares the FLAC output with the same track played
through the stock WAV path. To run the SH7263 cache model alongside a
probe, build the plugin with `scripts/cache/build_cache_plugin.sh` and
pass its path to `probe.py --plugin`.

## CDJ-850 firmware hooks

Eight writes to MAIN, none in the boot-critical closure, each behind the service-mode gate (in a power-on update mode the stock code runs and FLAC files are not listed):

- `flac`: the directory classifier `0x0C040C90` is reached only by `bsr`, so its 12 entry bytes become a jump to `__gate_flac_file_classify` (`sigpatch.EntryRedirect`); `cdj850/payload/stock.S` holds the moved bytes and goes on at `0x0C040C9C`. `.flac` becomes type 11 (WAV).
- `flac_header`, `flac_pcm`, `flac_size`, `flac_size2`, `flac_file_close`, `flac_audio_open`, `flac_audio_open2`: pool-word redirects of the USB audio calls (WAV header read, PCM read, file size twice, close, audio open twice). The open path detects native FLAC and reports the decoded WAV length; the WAV header and PCM readers serve a virtual PCM WAV while the decoder reads the original file through the stock file routines.

The decoder (`payload/decoder.c`, dr_flac) runs on a 16 KB stack of its own (`payload/flac_stack.s`, which also keeps `MACH`/`MACL` for MAIN): dr_flac's open takes a 4.4 KB frame, and the audio task (mp3ActTask, 7.5 KB of on-chip RAM) reached the file read 5.8 KB deep with it in the original build, against 2.5 KB for stock WAV playback. RAM in the payload's `.bss`: a 256 KB decoder arena, the 16 KB stack, a 2352-byte PCM sector and the 8 file slots, about 280 KB in all, between the other mods' variables (the stack's low end borders FLAC's own file slots).

### Decode speed

The decoder runs on a 200 MHz SH-2A without FPU, and the firmware asks for a lot of it at once: holding SEARCH reads a 0.41 s snippet every 7.57 s of the track, and every landing re-reads 16 s ahead and about 11 s behind (`docs/cdj850-modding.md`, section 4b.13). With stock dr_flac most of the time went to its 64-bit LPC predictor (taken for nearly all 16-bit subframes from `flac -5` to `-8`, since 16 + 15 + log2(order) > 32), its 4-way unrolled Rice loop, which spills on the SH-2A's 16 registers, and byte-wise PCM conversion and copies. `payload/decoder.c` now:

- decodes each Rice partition in `rice_residual()`, reached through `DRFLAC_RICE_RESIDUAL_HOOK`, the one local change in `vendor/dr_flac.h`. A code inside the current cache word is read in place, a code that runs into the next buffered word is joined inline with dr_flac's CRC-16 update, and anything else (refills, long runs) goes through dr_flac's own reader, so the bitstream and CRC state move exactly as in dr_flac;
- predicts with `mac.l` (32 x 32 + 64 into `MACH:MACL`): `braf` enters a 32-step ladder for the order, so every order and precision is exact with one instruction per coefficient. If `SR.S` is set (`mac.l` would saturate; the SH-2A has no `clrs`), the partition goes to dr_flac's scalar code;
- builds the WAV's little-endian sample words straight from the decoded subframes (`swap.b`/`xtrct`), and `memcpy` copies whole words.

Emulator instruction counts (`-icount`, the payload alone, a 150 s 16-bit track in the SEARCH/scratch scenario): 395 instructions per stereo sample before, 207 after. With the emulated CPU slowed to about 62 MIPS (`-icount shift=4`) a SEARCH snippet takes 155 ms instead of 244 ms, the first 2 s after releasing SEARCH arrive in about 0.4 s instead of 0.6 s, and the 16 s re-read takes 3.6 s instead of 5.7 s (stock WAV at the same speed: 21 ms per snippet, 0.9 s for the 16 s; the emulator's USB costs no time, so real USB adds to both). The decoded PCM matches the source WAV bit for bit in the QEMU folder probe, for the synthetic fixture and for real music encoded with `-8` and with `--lax -l 32`.

dr_flac is vendored at revision `7f032b984ae5dd3ab8a58721375aca9200f91965`, with the `DRFLAC_RICE_RESIDUAL_HOOK` hook as its only change. Its license is in the header. [Upstream source](https://github.com/mackron/dr_libs/blob/7f032b984ae5dd3ab8a58721375aca9200f91965/dr_flac.h)
