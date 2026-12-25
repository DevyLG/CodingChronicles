# Probability Calculator

Works out how many runs a rare drop should take, and how long that is. It runs in your terminal.

Open `Probability.exe`. Windows may warn that it's unsigned: click More info, then Run anyway.

## What's in it

- **F1 Calculator**: type the drop chance (`5`, `0.5` or `1/200`), how sure you want to be, how many you want and your time per run. The chart shows your chance run by run. Point at it to read any spot.
- **F2 Run tracker**: press Space at the end of each run and G when it drops. It times your runs, tells you how lucky or dry you are, and remembers everything for next time.
- **F3 Luck simulator**: sends 10,000 made-up players after the same drop, so you can see the spread from luckiest to unluckiest.

The colour follows the drop: grey for common, then green, blue, purple, orange and red for the rarest.

## Quick answers without the app

```bash
Probability -d 1/200 -s 90 -t 5:00
```

| Option | Meaning | If left out |
|---|---|---|
| `-d` | Drop chance: `5`, `0.5` or `1/200` | 5% |
| `-s` | How sure you want to be, in % | 90% |
| `-c` | How many drops you want | 1 |
| `-t` | Time per run: `5` (minutes), `1:30` or `90s` | no time shown |

## Running or changing the code

Needs Python 3.10 or newer.

```bash
pip install -r requirements.txt
python Probability.py
```

`Probability.py` is the app and `dropmath.py` is the maths. `build.bat` rebuilds the exe. To run the tests, `pip install pytest` and then `python -m pytest`.
