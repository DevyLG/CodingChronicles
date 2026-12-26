# CodingChronicles

Game tools, a Discord bot and other things I build, mostly for the **Lunar Enigma** Discord server.

| Project | What it does | Get it |
| --- | --- | --- |
| [Stellar Games](#stellar-games) | Watches your game and clicks, presses keys or plays recordings for you | [Download](https://github.com/DevyLG/CodingChronicles/raw/main/DevysAutomation/StellarGames/StellarGames.exe) (63 MB) |
| [Probability Calculator](#probability-calculator) | Works out how long a rare drop should take | [Download](https://github.com/DevyLG/CodingChronicles/raw/main/Probability%20Calculator/Probability.exe) (13 MB) |
| [Messager](#messager) | Locks messages so only friends with your key can read them | [Download](https://github.com/DevyLG/CodingChronicles/raw/main/Messager/Messager.exe) (17 MB) |
| [DevysAuto](#devysauto) | Lets you write game automation in Python, in plain words | [Python code](DevysAutomation) |
| [Discord bot](#discord-bot) | Moderation, tickets, giveaways, tournaments and more | [Python code](Discord_Bot) |

The downloads are for Windows and don't need Python. Windows may warn that they're unsigned: click **More info**, then **Run anyway**.

## Stellar Games

When a picture, color or timer shows up in your game, Stellar Games does the steps you picked. There's no code to write. It also has an auto clicker and can record and replay what you do.

![Stellar Games with a trigger that clicks a reward button when it shows up](images/stellar-games.png)

[How to set up your first trigger](DevysAutomation/StellarGames/README.md)

## Probability Calculator

Type in a drop chance to see how many runs it should take and how many hours that is. It can also track your runs and tell you how lucky or dry you are.

![Probability Calculator showing that a 5% drop takes 45 runs to be 90% sure](images/probability-calculator.png)

[More about the calculator](Probability%20Calculator/README.md)

## Messager

Type a message, copy the locked version and send it anywhere. Friends who have your key can paste it in and read it.

![Messager locking a message](images/messager.png)

[How keys work](Messager/README.md)

## DevysAuto

A Python module for writing your own game scripts on Windows. The helper saves buttons and spots from your screen, and your script uses them by name:

```python
import DevysAuto as auto

while auto.running():                  # F12 stops it
    auto.click("play button")          # something you saved in the helper
    auto.sleep(1)
```

<img src="images/devysauto-helper.png" alt="The DevysAuto Helper with a saved spot and a saved picture" width="300">

[All the commands](DevysAutomation/DevysAutomationModule/README.md)

Many online games ban automation, so check your game's rules before using DevysAuto or Stellar Games.

## Discord bot

The bot runs on slash commands, and `/help` lists the ones you can use.

- **Moderation:** warnings, mutes, purge and a word filter
- **Protection:** anti-spam, raid protection, a honeypot for spam bots and an audit log
- **Server setup:** welcome messages, role menus, auto-roles and locked nicknames
- **Community:** tickets, temporary voice channels, polls, giveaways, reminders and tournaments
- **Fun:** dice, coin flips, random teams your friends can join with a button, and a Rainbow Six Siege roulette the whole squad can roll together

To run your own, you need Python 3.12 or newer and a bot from the [Discord Developer Portal](https://discord.com/developers/applications) with all three privileged intents turned on.

1. In `Discord_Bot`, copy `.env.template` to `.env`, then fill in your bot token and your Discord user ID. Never share the token or upload `.env`.
2. In that same folder, run:

```bash
pip install -r requirements.txt
python main.py
```

## Get all the code

```bash
git clone https://github.com/DevyLG/CodingChronicles.git
```

## License

[GPL-3.0](LICENSE). Stellar Games uses the click engine from [Blur Auto Clicker](https://github.com/Blur009/Blur-AutoClicker) by Blur009.
