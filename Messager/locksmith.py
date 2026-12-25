"""Messager's keys and encryption. Nothing in here ever overwrites or deletes a key file."""
import hashlib
import re
from datetime import datetime
from pathlib import Path

from cryptography.fernet import Fernet, InvalidToken

DEFAULT = "private.key"
COLORS = ("#5fd38a", "#58a6ff", "#bd84ff", "#ffa63d", "#ff5f7e", "#3fd0c9", "#ffd84d", "#ff8ad8")
# Names Windows keeps for itself.
RESERVED = {"con", "prn", "aux", "nul"} | {f"{p}{n}" for p in ("com", "lpt") for n in range(1, 10)}


class KeyProblem(ValueError):
    """Something the person can fix, worded for them."""


class Key:
    """One key, with a colour and a picture that are the same for everyone who has it."""

    def __init__(self, text, path):
        self.text, self.path = text, Path(path)
        try:
            self.fernet = Fernet(text)
        except ValueError:
            raise KeyProblem("That isn't a Messager key") from None
        digest = hashlib.sha256(b"Messager picture:" + text.encode()).digest()
        self.color = COLORS[digest[0] % len(COLORS)]
        bits = int.from_bytes(digest[1:5], "big")
        # 8 rows of 4 squares, mirrored so it looks like a badge.
        half = [[bool(bits >> (row * 4 + col) & 1) for col in range(4)] for row in range(8)]
        self.picture = [row + row[::-1] for row in half]

    @property
    def name(self):
        return self.path.name


def load(path):
    path = Path(path)
    try:
        return Key(path.read_text("utf-8-sig").strip(), path)
    except FileNotFoundError:
        raise KeyProblem(f"Key file '{path}' not found! Use --genkey to generate one.") from None
    except (KeyProblem, UnicodeError):
        raise KeyProblem(f"'{path}' doesn't hold a working key.") from None
    except OSError as error:
        raise KeyProblem(f"Couldn't read '{path}': {error.strerror}") from None


def load_all(folder):
    """Every working key in the folder, private.key first, and the names of broken ones."""
    keys, broken = [], []
    for path in sorted(Path(folder).glob("*.key"), key=lambda p: (p.name != DEFAULT, p.name.lower())):
        try:
            keys.append(load(path))
        except KeyProblem:
            broken.append(path.name)
    return keys, broken


def write_new(path, text):
    """Save a key to a file that must not exist yet."""
    try:
        with open(path, "x", encoding="utf-8") as file:
            file.write(text)
    except FileExistsError:
        raise KeyProblem(f"{Path(path).name} already exists, so pick another name") from None
    except OSError as error:
        raise KeyProblem(f"Couldn't save it: {error.strerror}") from None


def generate(path):
    write_new(path, Fernet.generate_key().decode())
    return load(path)


def path_for(folder, name):
    """Turn what someone typed into a safe file name in the folder."""
    name = re.sub(r"\.key$", "", name.strip(), flags=re.IGNORECASE)
    if not name:
        raise KeyProblem("Give it a name first")
    if not re.fullmatch(r"\w[\w \-]*", name) or name.lower() in RESERVED:
        raise KeyProblem("Use only letters, numbers, spaces and dashes")
    return Path(folder) / f"{name.strip()}.key"


def lock(key, message):
    return key.fernet.encrypt(message.encode("utf-8", "replace")).decode()


def tidy(token):
    """Chat apps wrap long lines and people copy the quotes too, so drop anything extra."""
    return re.sub(r"[\s`\"'<>]", "", token)


def unlock(keys, token):
    """Try each key in turn. Returns (message, the key that worked, when it was locked)."""
    data = tidy(token).encode("ascii", "ignore")
    for key in keys:
        try:
            message = key.fernet.decrypt(data).decode("utf-8", "replace")
            return message, key, datetime.fromtimestamp(key.fernet.extract_timestamp(data))
        except InvalidToken:
            continue
    raise InvalidToken


def looks_locked(text):
    return tidy(text).startswith("gAAAA")


def printable(text):
    """Hide control characters, so a message can't mess with the terminal."""
    text = text.replace("\r\n", "\n").replace("\t", "    ")
    return "".join(c if c == "\n" or c.isprintable() or c == "\u200d" else "?" for c in text)
