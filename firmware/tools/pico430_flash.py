"""Windows first-flash launcher for the Waveshare ESP32-P4-Pico + YDP430BT009-V1 32 MiB profile.

The logic is shared in ydp430_flash.py; this entry point only binds the board.
"""

from functools import partial

import ydp430_flash

BOARD = ydp430_flash.PICO430
checked_images = partial(ydp430_flash.checked_images, BOARD)
select_image = partial(ydp430_flash.select_image, BOARD)

if __name__ == "__main__":
    ydp430_flash.run(BOARD)
