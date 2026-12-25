# Messager

Locks messages so only friends who have your key can read them. It runs in your terminal.

Open `Messager.exe`. Windows may warn that it's unsigned: click More info, then Run anyway.

## What's in it

- **F1 Lock**: type a message and watch it scramble. Press Enter to copy the locked version, then send it anywhere.
- **F2 Unlock**: paste a locked message to read it. Messager tries all of your keys, then says which one opened it and when it was locked.
- **F3 Keys**: switch keys, make a new one, copy one for a friend, or add one a friend sent you.

Each key has its own colour and picture. If you and a friend see the same picture, you have the same key.

## Your keys

Keys are the `.key` files next to Messager. Anyone who has one can read messages locked with it, so send it privately and never put it on GitHub. Messager never replaces or deletes a key. If you lose one, messages locked with it can't be opened.

## Quick use without the app

```bash
Messager --encode "Message"
Messager --decode "Locked message"
Messager --genkey
```

These use `private.key`. Add `--keyfile custom.key` to use another one. If you already have a `private.key`, `--genkey` needs a new name, such as `--genkey --keyfile friends.key`.

## Running or changing the code

Needs Python 3.10 or newer.

```bash
pip install -r requirements.txt
python Messager.py
```

`Messager.py` is the app, `locksmith.py` does the keys and locking, and `clipboard.py` does copy and paste. `build.bat` rebuilds the exe. To run the tests, `pip install pytest` and then `python -m pytest`.
