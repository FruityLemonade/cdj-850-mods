# CDJ-850 96/88.2 kHz WAV/AIFF mod (experimental)

Lets the CDJ-850 MAIN v1.13 load 96 kHz and 88.2 kHz WAV and AIFF files from USB. Stock firmware refuses them with "Not Loaded".

> **Experimental.** It has run on one CDJ-850 ([issue 24](https://github.com/FruityLemonade/cdj-850-mods/issues/24)): loading, pitch and the filter work, and 96 kHz/16-bit plays clean with the current filter. **24-bit files dropped out**: 11 times in 6 minutes at 88.2 kHz, about every 6.5 s at 96 kHz. That was before `wav_one_pass`, `cached_decode_buf`, `pcm_zero_copy` and the read-ahead below. With those, a 96 kHz/24-bit WAV has played on a real CDJ-850 (29 December 2026), with a noticeably shorter buffer that filled more slowly ([why](../flac/README.md#why-the-buffer-is-shorter)); dropouts were not counted. 88.2 kHz works on a real CDJ-850 at 16 and 24 bit (reported the same day). Keep the original update for recovery.

With [`flac`](../flac/README.md#882-and-96-khz) in the build, 88.2 and 96 kHz FLAC plays through the same gate and filter, and 88.2/96 kHz WAV and AIFF are read ahead in 32 KB blocks. That helps on sticks with small clusters (about a quarter of the playback read commands with 2 KB clusters) and changes little with 32 KB clusters, where stock already reads a cluster per command. 96 kHz/24-bit WAV and AIFF need 576 KB/s, about what the deck managed in total in those runs, so they have little or no margin. The same audio as FLAC needs less.

## How it works

Stock firmware resamples every USB track to 44.1 kHz/16-bit on the SH-2A before the DSP sees it (`pcm_rate_copy` 0x0C0F95E6, `pcm_resample_cubic` 0x0C0F97B8). Its rate tables already include 96000 and 88200. The only gate is `track_check_rate` (0x0C08E460), which allows WAV/AIFF at 44100 and 48000 only. The stock cubic interpolator has no low-pass, so material above 22 kHz would alias into the audio band.

Three PoolRedirects into the payload (`cdj850/payload/hires.c`):

| Patch | Pool word (reader) | Payload routine | Does |
|---|---|---|---|
| `hires` | 0x0C08D404 (0x0C08D32C) | `hires_track_check_rate` | accepts WAV/AIFF at 96000 or 88200, else stock check |
| `hires_rate_init` | 0x0C0BF814 (0x0C0BF746) | `hires_pcm_rate_init` | 96000: stock init, then the 48 kHz block pair 160/147. 88200: stock init as 44100 (plain copy) |
| `hires_rate_copy` | 0x0C0BFA4C (0x0C0BF894) | `hires_pcm_rate_copy` | for 96000/88200, halves each block with a halfband FIR, then stock copy |

Two one-halfword DataPatches fix the browser's tag readers. These have their own 44.1/48 kHz whitelist, and when they refuse a file the loaded track gets no title, not even its file name:

| Patch | Site | Change |
|---|---|---|
| `hires_wav_tags` | `wav_tag_read` (0x0C08993E) at 0x0C089A76 | 48000 `cmp/eq` → `cmp/ge` |
| `hires_aiff_tags` | `aiff_tag_read` (0x0C089E40) at 0x0C089FD8 | 48000 `cmp/eq` → `cmp/ge` |

So the tag readers accept every rate from 48000 up (44100 is compared just before). They only read tags. Whether a file plays is still decided by `track_check_rate`, so 176.4/192 kHz files now get their tags read but stay Not Loaded. For those, the record's rate nibble is 15 ("unknown", as `sample_rate_index_b` returns).

So a 96 kHz file goes 96 → 48 kHz (filtered, in the payload) → 44.1 kHz (the stock path a 48 kHz file takes, with its cubic resampler).

An 88.2 kHz file goes 88.2 → 44.1 kHz (filtered, in the payload) and nothing else: the payload runs the stock rate init as 44100, and at 44100 `pcm_rate_copy` copies the samples as they are. Stock's own 88.2 kHz block pair (640 in, 320 out) is never used, and no 88.2 kHz frame reaches the stock resampler.

| Rate | Filter | Passband | Stopband | Folds to | Cost | Delay |
|---|---|---|---|---|---|---|
| 96 kHz | 63 taps, Kaiser β 7.75, Q15 | 0.002 dB ripple to 20 kHz | 77 dB from 28 kHz | 24–28 kHz → 20–24 kHz | 32 MAC.W per output sample and channel; 61 instructions per input frame (5.9 M/s, 2.9 % of 200 MHz) | 31 input frames (0.32 ms) |
| 88.2 kHz | 107 taps, Kaiser β 8, Q15 | 0.0013 dB ripple to 20 kHz | 76 dB from 24.1 kHz | 22.05–24.1 kHz → 20–22.05 kHz | 54 MAC.W per output sample and channel; 84 instructions per input frame (7.4 M/s, 3.7 % of 200 MHz) | 53 input frames (0.60 ms) |

In both cases whatever folds back lands above 20 kHz. Every other rate is passed through untouched.

## Build and run

```sh
CDJ850_SH_ELF=/path/to/sh-elf- python3 mods/patch_main.py --model cdj850 --flash \
  extract/cdj850/flash_cdj850.bin build/hires.flash \
  hires hires_rate_init hires_rate_copy hires_wav_tags hires_aiff_tags
CDJ_MAIN_HIRES=1 ./start.sh
```

## QEMU results (folder browser, load track 1, PCM ring dump)

18 s stereo 24-bit tone files: 1 kHz left, 1.5 kHz right, plus a tone at -20 dB on the right of the hi-res files: 30 kHz in the 96 kHz files (it would alias to 14.1 kHz), 25 kHz in the 88.2 kHz files (it would alias to 19.1 kHz).

| Image | File | Result |
|---|---|---|
| stock | 96k WAV | Not Loaded, ring empty |
| gate only | 96k WAV | loads, tones at 999.9 / 1499.9 Hz, 30 kHz alias at 14.1 kHz **-21.9 dB** |
| gate + filter | 96k WAV | loads, tones at 999.9 / 1499.9 Hz, alias **-100.9 dB** (48 kHz control: -105.4 dB) |
| gate + filter | 96k AIFF | identical to the WAV |
| stock / gate + filter | 48k WAV | byte-identical rings |
| full mod | 96k WAV / AIFF | title row shows `Tone96k.wav` / `Tone96k.aif` (blank without the tag patches); audio byte-identical to gate + filter; remaining time counts down from 00:18:00 |
| full mod | 88.2k WAV / AIFF | loads, title row shows `Tone88k.wav` / `Tone88k.aif`, tones at 999.9 / 1499.9 Hz, 25 kHz alias at 19.1 kHz **-111 dB** (the noise floor; the left channel, without the tone, measures -112 dB), 793,786 frames with no phase jumps, WAV and AIFF rings byte-identical |
| full mod with 88.2k support | 96k WAV / AIFF, 48k WAV | rings byte-identical to the 96k-only build |

The filtered 96 kHz output lags the unfiltered one by 15 frames at 44.1 kHz (0.34 ms). This is the filter's delay and is not compensated. The decoded length is 793,794 frames against 793,799 unfiltered.

Known limits:

- **CPU cost** is counted in instructions, on the compiled payload in `tests/sh2a.py` (a 1280-frame block), not in cycles: MAC.W reads both operands from SDRAM, and cache and bus waits are not modelled. The first version (one multiply per coefficient on the pre-added pair, channels in separate passes, the history moved every 512 frames) took 194 instructions per input frame at 96 kHz and 293 at 88.2 kHz, 3.2 and 3.5 times as many. On a CDJ-850 that version dropped out on 88.2k/24 and 96k/16 files, which played clean with the filter switched off (issue #54). The current output is bit-identical to the first version's (`test_decimator_matches_the_plain_filter`; QEMU PCM rings byte-identical for 96k/24 and 88.2k/24).
- Not tested: INFO/ID3 tags inside a 96/88.2 kHz file (only the file-name title was checked), scratch and reverse on 96/88.2 kHz files, dropout counts for 24-bit files with the current build, WAVE_FORMAT_EXTENSIBLE files (still refused by the WAV parser).
