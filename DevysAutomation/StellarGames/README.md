# Stellar Games

Open `StellarGames.exe`. It watches your game and does things for you: when a
picture, color or timer shows up, it clicks, presses keys or plays a recording.

## First trigger

1. Click **Any window** at the top and pick your game.
2. Click **New trigger**, then **Click a picture when it shows up**.
3. Click **Capture from screen** and drag a box around the button in your game.
4. Press **F6**. Press it again to stop.

The target icon on a condition tests it right away and tells you how close it is.

## Keys

| Key | Does |
| --- | --- |
| F6 | Start or stop your triggers |
| F7 | Stop everything |
| F8 | Start or stop the plain auto clicker |
| F9 | Start or stop recording |

You can change these in Settings. Pushing the mouse into the top left corner
also stops everything.

## If something doesn't work

- **The game ignores clicks:** it probably runs as administrator. Use
  *Restart as administrator* in Settings.
- **Pictures aren't found:** run the game in borderless or windowed mode.
  Exclusive fullscreen can show up black to other programs.
- **Windows warns about the exe:** it isn't signed. Click *More info*, then
  *Run anyway*.
- **The Log page** says what fired and why something didn't.

Many online games ban automation. Check your game's rules first.

## Files

Profiles are saved in `%APPDATA%\StellarGames`. Import opens exported profiles
and also the detector and workflow files from the old Stellar Games.

- `stellar/` is the app. `engine.py` runs triggers, `model.py` lists every
  condition and step, `ui/` is the window.
- `blur_engine/` is Blur Auto Clicker's click engine as a DLL.
- `build.bat` rebuilds the exe.
- `tests/` has the tests: `pip install pytest`, then `pytest tests`.
  `windows_check.py` and `ui_check.py` drive a pretend game.

## License

GPL-3.0, because the click engine comes from
[Blur Auto Clicker](https://github.com/Blur009/Blur-AutoClicker) by Blur009.
The fonts are Chakra Petch and Barlow (SIL Open Font License). The exe also
includes Qt (LGPL-3.0), OpenCV (Apache 2.0), NumPy (BSD) and mss (MIT).
