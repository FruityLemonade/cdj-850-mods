# CDJ-850 96 kHz WAV/AIFF mod (experimental)

Lets the CDJ-850 MAIN v1.13 load 96 kHz WAV and AIFF files from USB. Stock firmware refuses them with "Not Loaded".

> **Experimental.** Tested only in the emulator (QEMU). Nothing of this mod has run on a deck yet. Keep the original update for recovery.

## How it works

Stock firmware resamples every USB track to 44.1 kHz/16-bit on the SH-2A before the DSP sees it (`pcm_rate_copy` 0x0C0F95E6, `pcm_resample_cubic` 0x0C0F97B8). Its rate tables already include 96000. The only gate is `track_check_rate` (0x0C08E460), which allows WAV/AIFF at 44100 and 48000 only. The stock cubic interpolator has no low-pass, so 96 kHz material above 22 kHz would alias into the audio band.

Three PoolRedirects into the payload (`cdj850/payload/hires.c`):

| Patch | Pool word (reader) | Payload routine | Does |
|---|---|---|---|
| `hires` | 0x0C08D404 (0x0C08D32C) | `hires_track_check_rate` | accepts WAV/AIFF at 96000, else stock check |
| `hires_rate_init` | 0x0C0BF814 (0x0C0BF746) | `hires_pcm_rate_init` | stock init, then for 96000 the 48 kHz block pair 160/147 |
| `hires_rate_copy` | 0x0C0BFA4C (0x0C0BF894) | `hires_pcm_rate_copy` | for 96000, halves each block with a halfband FIR, then stock copy |

Two one-halfword DataPatches fix the browser's tag readers. These have their own 44.1/48 kHz whitelist, and when they refuse a file the loaded track gets no title, not even its file name:

| Patch | Site | Change |
|---|---|---|
| `hires_wav_tags` | `wav_tag_read` (0x0C08993E) at 0x0C089A76 | 48000 `cmp/eq` → `cmp/ge` |
| `hires_aiff_tags` | `aiff_tag_read` (0x0C089E40) at 0x0C089FD8 | 48000 `cmp/eq` → `cmp/ge` |

So the tag readers accept every rate from 48000 up (44100 is compared just before). They only read tags. Whether a file plays is still decided by `track_check_rate`, so 88.2/176.4/192 kHz files now get their tags read but stay Not Loaded. For those, the record's rate nibble is 15 ("unknown", as `sample_rate_index_b` returns).

So a 96 kHz file goes 96 → 48 kHz (filtered, in the payload) → 44.1 kHz (the stock path a 48 kHz file takes). The filter is 63 taps, Kaiser β 7.75, Q15. Passband ripple is 0.002 dB to 20 kHz and stopband 77 dB from 28 kHz. 24–28 kHz folds to 20–24 kHz, above the audio band. It costs 16 multiplies per output sample and channel. Every other rate is passed through untouched.

88.2 kHz stays refused. Its 640-frame input block is twice any rate stock plays, and the buffers behind it are unverified.

## Build and run

```sh
CDJ850_SH_ELF=/path/to/sh-elf- python3 mods/patch_main.py --model cdj850 --flash \
  extract/cdj850/flash_cdj850.bin build/hires.flash \
  hires hires_rate_init hires_rate_copy hires_wav_tags hires_aiff_tags
CDJ_MAIN_HIRES=1 ./start.sh
```

## QEMU results (folder browser, load track 1, PCM ring dump)

18 s stereo 24-bit tone files: 1 kHz left, 1.5 kHz right, plus a 30 kHz tone at -20 dB on the right of the 96 kHz files.

| Image | File | Result |
|---|---|---|
| stock | 96k WAV | Not Loaded, ring empty |
| gate only | 96k WAV | loads, tones at 999.9 / 1499.9 Hz, 30 kHz alias at 14.1 kHz **-21.9 dB** |
| gate + filter | 96k WAV | loads, tones at 999.9 / 1499.9 Hz, alias **-100.9 dB** (48 kHz control: -105.4 dB) |
| gate + filter | 96k AIFF | identical to the WAV |
| stock / gate + filter | 48k WAV | byte-identical rings |
| full mod | 96k WAV / AIFF | title row shows `Tone96k.wav` / `Tone96k.aif` (blank without the tag patches); audio byte-identical to gate + filter; remaining time counts down from 00:18:00 |

The filtered output lags the unfiltered one by 15 frames at 44.1 kHz (0.34 ms). This is the filter's delay and is not compensated. The decoded length is 793,794 frames against 793,799 unfiltered.

Known limits:

- **CPU cost** is estimated, not measured (QEMU runs with `-icount`).
- Not tested: INFO/ID3 tags inside a 96 kHz file (only the file-name title was checked), cue, loop, scratch and reverse on 96 kHz files, USB throughput at 576 KB/s, rekordbox exports, WAVE_FORMAT_EXTENSIBLE files (still refused by the WAV parser), real hardware.
