# SPDX-License-Identifier: GPL-2.0-or-later
"""CDJ-350 MAIN v1.14 patch and startup layout."""
from c850loader import Startup
from sigpatch import Cave, ImageProfile

# The panel power-on check clears the pending byte and latches 1 (USB) or
# 2 (CD) into the update-mode byte when the corresponding keys are held.
# Hook trampolines (browse_sort_results) go into five unused debug shell
# handlers, 0x0C017782..0x0C017BD0 (1,102 bytes), as on the CDJ-850: only the
# shell command table (0x0C1399EC.., read by the shell at 0x0C0175E8) points
# to them.
MAIN_PROFILE = ImageProfile(
    flash_base=0x0C000000, loadtab_off=0, loadtab_n=0,
    ram_base=None, ram_end=None, byteorder='>',
    cave=Cave(
        handlers=(b'show semaphore info', b'show event flag info',
                  b'show data queue info', b'show mail box info',
                  b'show mutex info'),
        end=b'show message buffer info',
        sha256='7b4f4bbae8f7698eea22c85453deb87e58c3989184174f55317cc927f189f905',
    ),
    gate=(0x0C1CAF3D, 0x0C1CAF4A),
)
LOADER_STARTUP = Startup(
    clear=0x0C0AE3F4, bounds=0x0C139864,
    statics=0x0C1CC678, statics_end=0x0DCC2D34, blob_addr=0x0C1CC700,
    # The CDJ-850 region ends just below its CD sector ring (0x0DF79E00); on the
    # CDJ-350 nothing has shown 0x0DF70000.. to be free, so its region keeps the
    # old end and high guard 0x0DF6FFFC.
    region_end=0x0DF70000,
)

# These pool words fall in the static boot-critical closure: the USB audio
# words (flac) and utility_display's word for utility_draw_list (0x0C0666A4,
# read at 0x0C0665E8 only at UTILITY level 2; quant_loops' shared c350_ui
# list). The validator requires the stock branches of their service-mode gates.
GATED_BOOT_POOLS = frozenset((
    0x0C055BA4, 0x0C055634, 0x0C055644, 0x0C0B32D0, 0x0C0666A4,
    # exfat mount & type-3 FAT dispatcher words (service-mode updates run stock FAT)
    0x0C01D520, 0x0C01D528,
    0x0C0F8B58, 0x0C0F8B5C, 0x0C0F8B68, 0x0C0F8B6C, 0x0C0F8B78,
    0x0C0F8DE0, 0x0C0F8DEC, 0x0C0F8DF4, 0x0C0F8DFC, 0x0C0F8E00,
    0x0C0F8E08, 0x0C0F8E10, 0x0C0F902C, 0x0C0F9034, 0x0C0F9058,
    0x0C0F905C, 0x0C0F9068, 0x0C0F92A8, 0x0C0F92B8, 0x0C0F92C0,
    0x0C0F92CC, 0x0C0F92D4, 0x0C0F92DC, 0x0C0F94D0, 0x0C0F94F4,
    # usbb_link USB-B IRQ and FL text copy words (service-mode updates run stock)
    0x0C0F6304, 0x0C06901C,
    # waveform: the display pass's word for the phase meter (read at 0x0C05FC74)
    0x0C05FCB4,
    # c350_ui messages: the display pass's word for the panel packer (read at 0x0C0653C0)
    0x0C0654F4,
))
