"""A starting point. Copy this file and change it to make your own script."""

import DevysAuto as auto

auto.wait_for_key("f6")  # get into your game first, then press F6

while auto.running():  # F12 stops it
    auto.click(674, 799)

    # If the button shows up, click it, then click somewhere else.
    # Save "play button" in the DevysAuto Helper first, then take off the # signs.
    # if auto.click("play button"):
    #     auto.click(700, 350)

    # If this position turns green, click over here.
    if auto.is_color(800, 400, "green"):
        auto.click(650, 300)

    auto.sleep(0.2)
