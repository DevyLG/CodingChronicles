# DevysAuto

Write game automation scripts in plain words.

```python
import DevysAuto as auto

while auto.running():                  # F12 stops it
    auto.click("play button")          # something you saved in the helper
    auto.sleep(1)
```

## 1. Save things in the helper

Double-click **DevysAuto Helper.bat** (or run `auto.helper()`).

- **F8** saves the spot under your mouse, along with its color.
- **F9** lets you drag a box around a picture, like a button.

Give each one a name, and use that name in your script. **Test** shows you where it is on screen, and **Copy click** gives you the line of code.

Use a picture when the thing moves around or isn't always there. Use a spot when it's always in the same place.

## 2. Write a script

Copy `Example.py` and change it. Anywhere you see a name below, a position like `500, 300` works too.

**Mouse**

| Code | What it does |
| --- | --- |
| `auto.click("play button")` | Clicks it. Says `False` if the picture isn't on screen |
| `auto.click("play button", wait=10)` | Gives it up to 10 seconds to show up first |
| `auto.click()` | Clicks where the mouse is |
| `auto.right_click(500, 300)` | Right click. There's `double_click` too |
| `auto.drag("item", "backpack")` | Drags from one to the other |
| `auto.move(500, 300)` | Moves without clicking |
| `auto.scroll("down", 3)` | Turns the wheel |

**Keyboard**

| Code | What it does |
| --- | --- |
| `auto.press("e")` | Presses a key |
| `auto.press("ctrl+c")` | Presses a combo |
| `auto.hold("w", 2)` | Holds a key for 2 seconds |
| `auto.write("Hello!")` | Types text |

**Looking at the screen**

| Code | What it does |
| --- | --- |
| `if auto.see("play button"):` | Is it on screen? For a spot: is it still the color you saved? |
| `auto.wait_for("play button", 30)` | Waits up to 30 seconds for it |
| `auto.wait_until_gone("loading")` | Waits for it to go away |
| `auto.see_all("coin")` | A list of every copy on screen |
| `if auto.is_color(500, 300, "red"):` | Any kind of red. `"#ff0000"` checks for that exact red |
| `auto.wait_for_color("health bar", "green")` | Waits for a color |
| `auto.wait_for_change("health bar")` | Waits for the color to change |

**Running the script**

| Code | What it does |
| --- | --- |
| `while auto.running():` | Repeats until you press F12 |
| `auto.wait_for_key("f6")` | Waits for you to press F6, so you can get into the game first |
| `auto.sleep(0.5)` | Waits half a second |
| `auto.stop()` | Ends the loop from inside the script |
| `auto.set_stop_key("f10")` | Uses a different stop key |

F12 ends the script right away, even in the middle of a wait, and lets go of any keys it was holding.

## If something doesn't work

- **The game ignores clicks or keys:** if the game runs as administrator, run your script as administrator too.
- **It can't find a picture that's there:** snip it again at the game's current size, or try `auto.see("name", confidence=0.7)`.
- **Everything reads as black:** switch the game to borderless or windowed mode.
- **A package is missing:** run `pip install opencv-python mss numpy`. Only pictures and the helper need them.

Scripts written with the older names, like `findimg` and `pixel_matches`, still work.
