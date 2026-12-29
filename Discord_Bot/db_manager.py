import asyncio
import json
import logging
import os
import sqlite3
import time
from contextlib import contextmanager
from typing import NamedTuple

log = logging.getLogger("bot.database")

DB_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "bot_database.db")
BACKUP_PREFIX = "bot_database_"

# --- What is kept in memory ---
# Each entry maps an attribute of MyBot to the table behind it. Settings listed here are loaded at
# startup and changed through MyBot.add_to / remove_from / set_value / clear_value / set_flag,
# which update the database and the in-memory copy together. Enforced nicknames and join-to-create
# channels have a shape of their own, so MyBot has set_enforced_name and set_temp_generator for them.

# {guild_id: {value, ...}}  ->  (table, value column)
GUILD_SETS = {
    "bot_admins": ("bot_admins", "user_id"),
    "muted_members": ("muted_members", "user_id"),
    "voicebanned_members": ("voicebanned_members", "user_id"),
    "voice_muted_members": ("voice_muted_members", "user_id"),  # By the bot, not by staff. Lifted once they are in voice and not muted
    "blocked_words": ("blocked_words", "word"),
    "filter_exempt_roles": ("filter_exempt_roles", "role_id"),
    "filter_exempt_channels": ("filter_exempt_channels", "channel_id"),
    "ticket_staff_roles": ("ticket_staff_roles", "role_id"),
    "autoroles": ("autoroles", "role_id"),
}

# {guild_id: value}  ->  (table, value column)
GUILD_VALUES = {
    "honeypot_channels": ("honeypot_channels", "channel_id"),
    "honeypot_log_channels": ("honeypot_log_channels", "channel_id"),
    "mod_log_channels": ("mod_log_channels", "channel_id"),
    "boss_channels": ("boss_channels", "channel_id"),
    "joinshield_settings": ("joinshield_settings", "min_days"),
    "audit_log_enabled": ("audit_log_settings", "enabled"),
}

# {guild_id: {column: value, ...}}  ->  (table, value columns). Changed with set_value / clear_value too.
GUILD_RECORDS = {
    "welcome_settings": ("welcome_settings", ("channel_id", "welcome_msg", "goodbye_msg")),
}

# {guild_id, ...}  ->  table
GUILD_FLAGS = {
    "antispam_guilds": "antispam_guilds",                  # Spam and raid protection is switched on
    "invite_block_guilds": "invite_block_guilds",          # It also deletes invites to other servers
    "name_enforced_guilds": "name_enforced_guilds",        # Nickname enforcement is switched on
    "name_enforce_all_guilds": "name_enforce_all_guilds",  # Every registered nickname is enforced by default
}

# {channel_id, ...}  ->  mode in channel_toggles
CHANNEL_MODES = {
    "reddit_mode_channels": "reddit",
    "smash_or_pass_channels": "smash_or_pass",
}

# Messages with buttons that keep their state as JSON (cogs/live.py)
# table  ->  (ID column, column with the time since when it can be forgotten, or NULL for never)
LIVE_TABLES = {
    "squads": ("squad_id", "updated_at"),
    "tournaments": ("tournament_id", "updated_at"),
    "card_polls": ("poll_id", "closes_at"),
}

SCHEMA = """
CREATE TABLE IF NOT EXISTS bot_admins (guild_id INTEGER, user_id INTEGER, PRIMARY KEY (guild_id, user_id));
CREATE TABLE IF NOT EXISTS voicebanned_members (guild_id INTEGER, user_id INTEGER, PRIMARY KEY (guild_id, user_id));
CREATE TABLE IF NOT EXISTS muted_members (guild_id INTEGER, user_id INTEGER, PRIMARY KEY (guild_id, user_id));
CREATE TABLE IF NOT EXISTS voice_muted_members (guild_id INTEGER, user_id INTEGER, PRIMARY KEY (guild_id, user_id));
CREATE TABLE IF NOT EXISTS timed_mutes (guild_id INTEGER, user_id INTEGER, unmute_time INTEGER, PRIMARY KEY (guild_id, user_id));
CREATE TABLE IF NOT EXISTS channel_toggles (channel_id INTEGER, mode TEXT, PRIMARY KEY (channel_id, mode));
CREATE TABLE IF NOT EXISTS global_settings (key TEXT PRIMARY KEY, value TEXT);

CREATE TABLE IF NOT EXISTS name_enforced_guilds (guild_id INTEGER PRIMARY KEY);
CREATE TABLE IF NOT EXISTS name_enforce_all_guilds (guild_id INTEGER PRIMARY KEY);
CREATE TABLE IF NOT EXISTS enforced_names (
    guild_id INTEGER, user_id INTEGER, nickname TEXT, enforcement_state TEXT DEFAULT 'default',
    PRIMARY KEY (guild_id, user_id)
);

CREATE TABLE IF NOT EXISTS boss_channels (guild_id INTEGER PRIMARY KEY, channel_id INTEGER);
CREATE TABLE IF NOT EXISTS mod_log_channels (guild_id INTEGER PRIMARY KEY, channel_id INTEGER);
CREATE TABLE IF NOT EXISTS audit_log_settings (guild_id INTEGER PRIMARY KEY, enabled INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS honeypot_channels (guild_id INTEGER PRIMARY KEY, channel_id INTEGER);
CREATE TABLE IF NOT EXISTS honeypot_log_channels (guild_id INTEGER PRIMARY KEY, channel_id INTEGER);
CREATE TABLE IF NOT EXISTS joinshield_settings (guild_id INTEGER PRIMARY KEY, min_days INTEGER);
CREATE TABLE IF NOT EXISTS antispam_guilds (guild_id INTEGER PRIMARY KEY);
CREATE TABLE IF NOT EXISTS invite_block_guilds (guild_id INTEGER PRIMARY KEY);
-- previous is the @everyone send_messages setting (1, 0 or NULL) the channel had before its lockdown
CREATE TABLE IF NOT EXISTS lockdowns (channel_id INTEGER PRIMARY KEY, guild_id INTEGER, previous INTEGER);

CREATE TABLE IF NOT EXISTS blocked_words (guild_id INTEGER, word TEXT, PRIMARY KEY (guild_id, word));
CREATE TABLE IF NOT EXISTS filter_exempt_roles (guild_id INTEGER, role_id INTEGER, PRIMARY KEY (guild_id, role_id));
CREATE TABLE IF NOT EXISTS filter_exempt_channels (guild_id INTEGER, channel_id INTEGER, PRIMARY KEY (guild_id, channel_id));
CREATE TABLE IF NOT EXISTS warnings (
    warn_id INTEGER PRIMARY KEY AUTOINCREMENT, guild_id INTEGER, user_id INTEGER, moderator_id INTEGER,
    reason TEXT, timestamp DATETIME DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS giveaways (
    giveaway_id INTEGER PRIMARY KEY AUTOINCREMENT, guild_id INTEGER, channel_id INTEGER, message_id INTEGER,
    prize TEXT, winner_count INTEGER, end_time INTEGER, active INTEGER DEFAULT 1
);
CREATE TABLE IF NOT EXISTS giveaway_entries (giveaway_id INTEGER, user_id INTEGER, PRIMARY KEY (giveaway_id, user_id));
CREATE TABLE IF NOT EXISTS role_menus (message_id INTEGER PRIMARY KEY, guild_id INTEGER, channel_id INTEGER);
CREATE TABLE IF NOT EXISTS role_menu_options (
    message_id INTEGER, role_id INTEGER, label TEXT, emoji TEXT, PRIMARY KEY (message_id, role_id)
);
CREATE TABLE IF NOT EXISTS polls (
    message_id INTEGER PRIMARY KEY, guild_id INTEGER, channel_id INTEGER, question TEXT, options_json TEXT
);
CREATE TABLE IF NOT EXISTS poll_votes (
    message_id INTEGER, user_id INTEGER, option_index INTEGER, PRIMARY KEY (message_id, user_id)
);
-- polls and poll_votes hold polls from before the card design. state_json is described in cogs/polls.py.
-- end_time is when the bot still has to end the poll by itself, or NULL. closes_at is when it ends or ended, or NULL
CREATE TABLE IF NOT EXISTS card_polls (
    poll_id INTEGER PRIMARY KEY AUTOINCREMENT, guild_id INTEGER, channel_id INTEGER, message_id INTEGER,
    end_time INTEGER, state_json TEXT, closes_at INTEGER
);
CREATE TABLE IF NOT EXISTS tournaments (
    tournament_id INTEGER PRIMARY KEY AUTOINCREMENT, guild_id INTEGER, host_id INTEGER, state_json TEXT, updated_at INTEGER
);
-- state_json is described in cogs/squads.py
CREATE TABLE IF NOT EXISTS squads (squad_id INTEGER PRIMARY KEY AUTOINCREMENT, state_json TEXT, updated_at INTEGER);

CREATE TABLE IF NOT EXISTS ticket_staff_roles (guild_id INTEGER, role_id INTEGER, PRIMARY KEY (guild_id, role_id));
CREATE TABLE IF NOT EXISTS active_tickets (
    channel_id INTEGER PRIMARY KEY, guild_id INTEGER, user_id INTEGER, UNIQUE (guild_id, user_id)
);
CREATE TABLE IF NOT EXISTS autoroles (guild_id INTEGER, role_id INTEGER, PRIMARY KEY (guild_id, role_id));
CREATE TABLE IF NOT EXISTS temp_voice_generators (channel_id INTEGER PRIMARY KEY, guild_id INTEGER);
CREATE TABLE IF NOT EXISTS temp_voice_channels (channel_id INTEGER PRIMARY KEY, guild_id INTEGER, owner_id INTEGER);
CREATE TABLE IF NOT EXISTS welcome_settings (
    guild_id INTEGER PRIMARY KEY, channel_id INTEGER, welcome_msg TEXT, goodbye_msg TEXT
);
CREATE TABLE IF NOT EXISTS reminders (
    reminder_id INTEGER PRIMARY KEY AUTOINCREMENT, guild_id INTEGER, user_id INTEGER, channel_id INTEGER,
    message TEXT, due_time INTEGER, interval_seconds INTEGER DEFAULT 0
);
-- The tables for pets and coins are made in _migrate(), because their first rows come from older tables
CREATE TABLE IF NOT EXISTS shop_roles (guild_id INTEGER, role_id INTEGER, price INTEGER, PRIMARY KEY (guild_id, role_id));
-- Small teams of people from any server (cogs/petguilds.py). They have nothing to do with a guild_id
CREATE TABLE IF NOT EXISTS pet_guilds (pet_guild INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL UNIQUE COLLATE NOCASE, leader_id INTEGER NOT NULL, xp INTEGER NOT NULL DEFAULT 0);
-- Which of the week's quests a guild already finished, so each one counts once
CREATE TABLE IF NOT EXISTS pet_guild_quests (pet_guild INTEGER, week TEXT, quest INTEGER, PRIMARY KEY (pet_guild, week, quest));
CREATE TABLE IF NOT EXISTS pet_guild_members (user_id INTEGER PRIMARY KEY, pet_guild INTEGER NOT NULL, joined INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS pet_guild_invites (pet_guild INTEGER, user_id INTEGER, invited INTEGER NOT NULL, PRIMARY KEY (pet_guild, user_id));
-- One boss each weekend for everybody. weekend is the date of its Friday, and pet_guild the one they were in when they first helped it
CREATE TABLE IF NOT EXISTS bosses (weekend TEXT PRIMARY KEY, species TEXT NOT NULL, health INTEGER NOT NULL, ends INTEGER NOT NULL, ended INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS boss_hits (
    weekend TEXT, user_id INTEGER, damage INTEGER NOT NULL, hits INTEGER NOT NULL, last_at INTEGER NOT NULL, pet_guild INTEGER, PRIMARY KEY (weekend, user_id)
);
"""

class Giveaway(NamedTuple):
    """One giveaway. The field names are the columns of its table."""
    giveaway_id: int
    guild_id: int
    channel_id: int
    message_id: int
    prize: str
    winner_count: int
    end_time: int
    required_role_id: int | None
    active: int
    winners_json: str | None

    @property
    def winners(self) -> list[int]:
        """Everyone who has won so far, including rerolls."""
        return json.loads(self.winners_json or "[]")

GIVEAWAY_COLUMNS = ", ".join(Giveaway._fields)


class DatabaseManager:
    """All SQLite access. Every public async method runs off the event loop; writes take turns."""

    def __init__(self, db_path=DB_FILE):
        self.db_path = db_path
        self.write_lock = asyncio.Lock()

    # --- Core helpers ---

    def _get_conn(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path, timeout=30.0)
        conn.execute("PRAGMA synchronous = NORMAL")
        return conn

    @contextmanager
    def _transaction(self):
        """All-or-nothing group of writes on a connection that is always closed."""
        conn = self._get_conn()
        try:
            conn.execute("BEGIN IMMEDIATE TRANSACTION")
            yield conn
            conn.commit()
        except BaseException:
            conn.rollback()
            raise
        finally:
            conn.close()

    async def _transact(self, work):
        """Runs work(connection) in one transaction and returns its result."""
        def run():
            with self._transaction() as conn:
                return work(conn)
        async with self.write_lock:
            return await asyncio.to_thread(run)

    async def _write(self, sql: str, params: tuple = ()) -> sqlite3.Cursor:
        """Runs a single write. The cursor's rowcount and lastrowid stay readable."""
        return await self._transact(lambda conn: conn.execute(sql, params))

    async def _fetch(self, sql: str, params: tuple = ()) -> list[tuple]:
        def run():
            conn = self._get_conn()
            try:
                return conn.execute(sql, params).fetchall()
            finally:
                conn.close()
        return await asyncio.to_thread(run)

    async def _fetch_one(self, sql: str, params: tuple = ()) -> tuple | None:
        rows = await self._fetch(sql, params)
        return rows[0] if rows else None

    # --- Backups ---

    async def async_backup(self, max_age: int, keep: int) -> str | None:
        """Copies the database into the backups folder if the newest copy is older than max_age seconds.

        Keeps the newest copies and deletes the rest. Returns the new file's name, or None if it wasn't time yet.
        """
        return await asyncio.to_thread(self._backup, max_age, keep)

    def _backup(self, max_age: int, keep: int) -> str | None:
        folder = os.path.join(os.path.dirname(self.db_path), "backups")
        os.makedirs(folder, exist_ok=True)

        def saved() -> list[str]:
            # The date in the name puts them in order
            return sorted(name for name in os.listdir(folder) if name.startswith(BACKUP_PREFIX) and name.endswith(".db"))

        existing = saved()
        if existing and 0 <= time.time() - os.path.getmtime(os.path.join(folder, existing[-1])) < max_age:
            return None

        name = time.strftime(f"{BACKUP_PREFIX}%Y-%m-%d_%H%M%S.db")
        unfinished = os.path.join(folder, "unfinished.tmp")
        if os.path.exists(unfinished):
            os.remove(unfinished)
        source, copy = self._get_conn(), sqlite3.connect(unfinished)
        try:
            source.backup(copy)
            copy.execute("PRAGMA journal_mode = DELETE")  # So the backup is a single file
            result = copy.execute("PRAGMA quick_check").fetchone()[0]
        finally:
            copy.close()
            source.close()
        if result != "ok":
            raise sqlite3.DatabaseError(f"The copy is damaged: {result}")
        os.replace(unfinished, os.path.join(folder, name))
        for old in saved()[:-keep]:
            os.remove(os.path.join(folder, old))
        return name

    # --- Setup & migrations ---

    async def init_db(self):
        await asyncio.to_thread(self.initialize_tables)

    def initialize_tables(self):
        """Creates missing tables and upgrades databases made by older versions of the bot."""
        conn = self._get_conn()
        try:
            conn.execute("PRAGMA journal_mode = WAL")
            conn.executescript(SCHEMA)
        finally:
            conn.close()
        with self._transaction() as conn:
            self._migrate(conn)

    def _migrate(self, conn: sqlite3.Connection):
        def has_table(name):
            return conn.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?", (name,)).fetchone() is not None

        def columns(table):
            return {row[1]: row for row in conn.execute(f"PRAGMA table_info({table})")}

        def add_column(table, column, definition):
            if column not in columns(table):
                log.info("Upgrading %s: adding %s", table, column)
                conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")

        # Tables from before the bot supported several servers can't be converted: they don't say which server a row was for
        for table, definition in (
            ("voicebanned_members", "guild_id INTEGER, user_id INTEGER"),
            ("muted_members", "guild_id INTEGER, user_id INTEGER"),
            ("enforced_names", "guild_id INTEGER, user_id INTEGER, nickname TEXT, enforcement_state TEXT DEFAULT 'default'"),
        ):
            if "guild_id" not in columns(table):
                log.warning("Rebuilding %s for multi-server support", table)
                conn.execute(f"DROP TABLE {table}")
                conn.execute(f"CREATE TABLE {table} ({definition}, PRIMARY KEY (guild_id, user_id))")

        # Older versions allowed only one mode per channel
        if sum(1 for column in columns("channel_toggles").values() if column[5]) == 1:
            log.info("Upgrading channel_toggles: allowing several modes per channel")
            conn.execute("ALTER TABLE channel_toggles RENAME TO channel_toggles_old")
            conn.execute("CREATE TABLE channel_toggles (channel_id INTEGER, mode TEXT, PRIMARY KEY (channel_id, mode))")
            conn.execute("INSERT OR IGNORE INTO channel_toggles (channel_id, mode) SELECT channel_id, mode FROM channel_toggles_old")
            conn.execute("DROP TABLE channel_toggles_old")

        # Even older versions had one table per mode
        for table, mode in (("reddit_mode_channels", "reddit"), ("smash_or_pass_channels", "smash_or_pass")):
            if has_table(table):
                conn.execute(f"INSERT OR IGNORE INTO channel_toggles (channel_id, mode) SELECT channel_id, ? FROM {table}", (mode,))
                conn.execute(f"DROP TABLE {table}")

        # One open ticket per member
        if not any(index[2] for index in conn.execute("PRAGMA index_list(active_tickets)")):
            conn.execute("CREATE UNIQUE INDEX idx_active_tickets_guild_user ON active_tickets (guild_id, user_id)")

        if has_table("ticket_settings"):
            conn.execute(
                "INSERT OR IGNORE INTO ticket_staff_roles (guild_id, role_id) "
                "SELECT guild_id, staff_role_id FROM ticket_settings WHERE staff_role_id"
            )
            conn.execute("DROP TABLE ticket_settings")

        # Name enforcement used to have one bot-wide switch
        row = conn.execute("SELECT value FROM global_settings WHERE key = 'name_enforcement_on'").fetchone()
        if row:
            if row[0] == '1':
                conn.execute("INSERT OR IGNORE INTO name_enforce_all_guilds (guild_id) SELECT guild_id FROM name_enforced_guilds")
            conn.execute("DELETE FROM global_settings WHERE key = 'name_enforcement_on'")

        # Used to list only people whose mute had ended while they were out of voice. For those who are muted right now,
        # nobody wrote down who muted them in voice, so assume it was the bot, or they could stay silent forever
        if has_table("pending_voice_unmutes"):
            for table in ("pending_voice_unmutes", "muted_members"):
                conn.execute(f"INSERT OR IGNORE INTO voice_muted_members (guild_id, user_id) SELECT guild_id, user_id FROM {table}")
            conn.execute("DROP TABLE pending_voice_unmutes")

        # Tournaments used to keep their host only in a column of its own
        conn.execute(
            "UPDATE tournaments SET state_json = json_set(state_json, '$.host', host_id) "
            "WHERE json_valid(state_json) AND json_extract(state_json, '$.host') IS NULL"
        )

        # Polls used to be kept forever. The ones that have already ended get their full time from now on
        if "closes_at" not in columns("card_polls"):
            add_column("card_polls", "closes_at", "INTEGER")
            conn.execute(
                "UPDATE card_polls SET closes_at = CASE WHEN json_extract(state_json, '$.ended') THEN ? ELSE json_extract(state_json, '$.end') END "
                "WHERE json_valid(state_json)", (int(time.time()),)
            )

        # Everybody has one team of pets and one wallet for all servers. state_json is described in cogs/pet.py.
        # The tables pets, own_pets, wallets, pet_saves and purses are from when it was per server, and nothing uses them anymore
        if not has_table("global_pets"):
            conn.execute("CREATE TABLE global_pets (user_id INTEGER PRIMARY KEY, state_json TEXT NOT NULL)")
            conn.execute(
                "CREATE TABLE global_wallets (user_id INTEGER PRIMARY KEY, coins INTEGER NOT NULL DEFAULT 0 CHECK (coins >= 0), "
                "daily_at INTEGER NOT NULL DEFAULT 0, streak INTEGER NOT NULL DEFAULT 0)"
            )
            if has_table("pet_saves"):
                from cogs.pet_adventure import combine
                log.info("Upgrading pets and coins: one team and wallet for all servers")
                saves = {}
                for user_id, state in conn.execute("SELECT user_id, state_json FROM pet_saves ORDER BY guild_id"):
                    saves.setdefault(user_id, []).append(json.loads(state))
                conn.executemany("INSERT INTO global_pets VALUES (?, ?)", [(user_id, json.dumps(combine(states))) for user_id, states in saves.items()])
                conn.execute("INSERT INTO global_wallets SELECT user_id, SUM(coins), MAX(daily_at), MAX(streak) FROM purses GROUP BY user_id")

        add_column("giveaways", "required_role_id", "INTEGER")
        add_column("pet_guilds", "xp", "INTEGER NOT NULL DEFAULT 0")
        add_column("giveaways", "winners_json", "TEXT")
        add_column("reminders", "interval_seconds", "INTEGER DEFAULT 0")

    # --- In-memory settings ---

    async def get_all_data(self) -> dict:
        return await asyncio.to_thread(self.load_all)

    def load_all(self) -> dict:
        """Everything MyBot keeps in memory, keyed by attribute name."""
        conn = self._get_conn()
        try:
            data = {}
            for name, (table, column) in GUILD_SETS.items():
                data[name] = {}
                for guild_id, value in conn.execute(f"SELECT guild_id, {column} FROM {table}"):
                    data[name].setdefault(guild_id, set()).add(value)
            for name, (table, column) in GUILD_VALUES.items():
                data[name] = dict(conn.execute(f"SELECT guild_id, {column} FROM {table}"))
            for name, (table, columns) in GUILD_RECORDS.items():
                rows = conn.execute(f"SELECT guild_id, {', '.join(columns)} FROM {table}")
                data[name] = {guild_id: dict(zip(columns, values)) for guild_id, *values in rows}
            for name, table in GUILD_FLAGS.items():
                data[name] = {guild_id for (guild_id,) in conn.execute(f"SELECT guild_id FROM {table}")}
            for name, mode in CHANNEL_MODES.items():
                data[name] = {channel_id for (channel_id,) in conn.execute("SELECT channel_id FROM channel_toggles WHERE mode = ?", (mode,))}

            data["temp_generators"] = {channel_id for (channel_id,) in conn.execute("SELECT channel_id FROM temp_voice_generators")}
            data["pet_owners"] = {user_id for (user_id,) in conn.execute("SELECT user_id FROM global_pets")}
            data["enforced_names"] = {}
            for guild_id, user_id, nickname, state in conn.execute("SELECT guild_id, user_id, nickname, enforcement_state FROM enforced_names"):
                data["enforced_names"].setdefault(guild_id, {})[user_id] = (nickname, state)
            data["tracked_messages"] = {
                message_id for (message_id,) in conn.execute(
                    "SELECT message_id FROM role_menus UNION SELECT message_id FROM giveaways UNION SELECT message_id FROM polls "
                    "UNION SELECT message_id FROM card_polls WHERE message_id IS NOT NULL"
                )
            }
            return data
        finally:
            conn.close()

    async def async_add_to_set(self, name: str, guild_id: int, value):
        table, column = GUILD_SETS[name]
        await self._write(f"INSERT OR IGNORE INTO {table} (guild_id, {column}) VALUES (?, ?)", (guild_id, value))

    async def async_remove_from_set(self, name: str, guild_id: int, value):
        table, column = GUILD_SETS[name]
        await self._write(f"DELETE FROM {table} WHERE guild_id = ? AND {column} = ?", (guild_id, value))

    async def async_set_value(self, name: str, guild_id: int, value):
        if name in GUILD_RECORDS:
            table, columns = GUILD_RECORDS[name]
            values = [value[column] for column in columns]
        else:
            table, column = GUILD_VALUES[name]
            columns, values = (column,), [value]
        await self._write(
            f"INSERT OR REPLACE INTO {table} (guild_id, {', '.join(columns)}) VALUES (?{', ?' * len(columns)})", (guild_id, *values)
        )

    async def async_clear_value(self, name: str, guild_id: int):
        table = (GUILD_RECORDS.get(name) or GUILD_VALUES[name])[0]
        await self._write(f"DELETE FROM {table} WHERE guild_id = ?", (guild_id,))

    async def async_set_flag(self, name: str, guild_id: int, enabled: bool):
        if enabled:
            await self._write(f"INSERT OR IGNORE INTO {GUILD_FLAGS[name]} (guild_id) VALUES (?)", (guild_id,))
        else:
            await self._write(f"DELETE FROM {GUILD_FLAGS[name]} WHERE guild_id = ?", (guild_id,))

    async def async_set_channel_mode(self, name: str, channel_id: int, enabled: bool):
        params = (channel_id, CHANNEL_MODES[name])
        if enabled:
            await self._write("INSERT OR IGNORE INTO channel_toggles (channel_id, mode) VALUES (?, ?)", params)
        else:
            await self._write("DELETE FROM channel_toggles WHERE channel_id = ? AND mode = ?", params)

    async def async_set_enforced_name(self, guild_id: int, user_id: int, nickname: str, state: str):
        await self._write(
            "INSERT OR REPLACE INTO enforced_names (guild_id, user_id, nickname, enforcement_state) VALUES (?, ?, ?, ?)",
            (guild_id, user_id, nickname, state)
        )

    async def async_remove_enforced_name(self, guild_id: int, user_id: int):
        await self._write("DELETE FROM enforced_names WHERE guild_id = ? AND user_id = ?", (guild_id, user_id))

    # --- Bot-wide settings ---

    async def async_get_setting(self, key: str) -> str | None:
        row = await self._fetch_one("SELECT value FROM global_settings WHERE key = ?", (key,))
        return row[0] if row else None

    async def async_set_setting(self, key: str, value: str):
        await self._write("INSERT OR REPLACE INTO global_settings (key, value) VALUES (?, ?)", (key, value))

    # --- Clean-up after deleted messages and channels ---

    async def async_forget_messages(self, message_ids):
        """Drops the role menus, giveaways and polls that belonged to deleted messages."""
        ids = [(message_id,) for message_id in message_ids]

        def work(conn):
            conn.executemany("DELETE FROM giveaway_entries WHERE giveaway_id IN (SELECT giveaway_id FROM giveaways WHERE message_id = ?)", ids)
            for table in ("giveaways", "role_menus", "role_menu_options", "polls", "poll_votes", "card_polls"):
                conn.executemany(f"DELETE FROM {table} WHERE message_id = ?", ids)
        await self._transact(work)

    async def async_forget_channel(self, channel_id: int):
        """Drops per-channel records of a deleted channel."""
        def work(conn):
            for table in ("active_tickets", "temp_voice_generators", "lockdowns", "channel_toggles", "filter_exempt_channels"):
                conn.execute(f"DELETE FROM {table} WHERE channel_id = ?", (channel_id,))
        await self._transact(work)

    # --- Warnings ---

    async def async_add_warning(self, guild_id: int, user_id: int, moderator_id: int, reason: str) -> int:
        """Adds a warning and returns how many the member now has."""
        def work(conn):
            conn.execute(
                "INSERT INTO warnings (guild_id, user_id, moderator_id, reason) VALUES (?, ?, ?, ?)",
                (guild_id, user_id, moderator_id, reason)
            )
            return conn.execute("SELECT COUNT(*) FROM warnings WHERE guild_id = ? AND user_id = ?", (guild_id, user_id)).fetchone()[0]
        return await self._transact(work)

    async def async_get_warnings(self, guild_id: int, user_id: int):
        """Newest first: (moderator_id, reason, timestamp as UTC text)."""
        return await self._fetch(
            "SELECT moderator_id, reason, timestamp FROM warnings WHERE guild_id = ? AND user_id = ? ORDER BY warn_id DESC",
            (guild_id, user_id)
        )

    async def async_clear_warnings(self, guild_id: int, user_id: int) -> int:
        return (await self._write("DELETE FROM warnings WHERE guild_id = ? AND user_id = ?", (guild_id, user_id))).rowcount

    # --- Timed mutes & lockdowns ---

    async def async_set_timed_mute(self, guild_id: int, user_id: int, unmute_time: int):
        await self._write("INSERT OR REPLACE INTO timed_mutes (guild_id, user_id, unmute_time) VALUES (?, ?, ?)", (guild_id, user_id, unmute_time))

    async def async_remove_timed_mute(self, guild_id: int, user_id: int):
        await self._write("DELETE FROM timed_mutes WHERE guild_id = ? AND user_id = ?", (guild_id, user_id))

    async def async_get_timed_mutes(self) -> dict[tuple[int, int], int]:
        """When each timed mute ends, as {(guild_id, user_id): time}."""
        rows = await self._fetch("SELECT guild_id, user_id, unmute_time FROM timed_mutes")
        return {(guild_id, user_id): ends for guild_id, user_id, ends in rows}

    async def async_get_due_mutes(self, now: int):
        return await self._fetch("SELECT guild_id, user_id FROM timed_mutes WHERE unmute_time <= ?", (now,))

    async def async_add_lockdown(self, channel_id: int, guild_id: int, previous: bool | None) -> bool:
        """Records a lockdown. Returns False (keeping the original record) if the channel is already locked."""
        cursor = await self._write(
            "INSERT OR IGNORE INTO lockdowns (channel_id, guild_id, previous) VALUES (?, ?, ?)", (channel_id, guild_id, previous)
        )
        return cursor.rowcount > 0

    async def async_get_lockdown(self, channel_id: int) -> tuple[bool, bool | None]:
        """Returns (is_locked, previous send_messages setting)."""
        row = await self._fetch_one("SELECT previous FROM lockdowns WHERE channel_id = ?", (channel_id,))
        if row is None:
            return False, None
        return True, None if row[0] is None else bool(row[0])

    async def async_remove_lockdown(self, channel_id: int):
        await self._write("DELETE FROM lockdowns WHERE channel_id = ?", (channel_id,))

    async def async_get_locked_channels(self, guild_id: int) -> list[int]:
        return [row[0] for row in await self._fetch("SELECT channel_id FROM lockdowns WHERE guild_id = ?", (guild_id,))]

    # --- Giveaways ---

    async def async_create_giveaway(self, guild_id, channel_id, message_id, prize, winner_count, end_time, required_role_id=None) -> int:
        cursor = await self._write(
            "INSERT INTO giveaways (guild_id, channel_id, message_id, prize, winner_count, end_time, required_role_id) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (guild_id, channel_id, message_id, prize, winner_count, end_time, required_role_id)
        )
        return cursor.lastrowid

    async def async_update_giveaway_message(self, giveaway_id: int, message_id: int):
        await self._write("UPDATE giveaways SET message_id = ? WHERE giveaway_id = ?", (message_id, giveaway_id))

    async def async_load_active_giveaways(self) -> list[Giveaway]:
        return [Giveaway(*row) for row in await self._fetch(f"SELECT {GIVEAWAY_COLUMNS} FROM giveaways WHERE active = 1")]

    async def async_get_giveaway(self, giveaway_id: int, guild_id: int) -> Giveaway | None:
        """Returns None if it isn't from this server."""
        row = await self._fetch_one(f"SELECT {GIVEAWAY_COLUMNS} FROM giveaways WHERE giveaway_id = ? AND guild_id = ?", (giveaway_id, guild_id))
        return Giveaway(*row) if row else None

    async def async_list_giveaways(self, guild_id: int, active: bool):
        """The latest 25 as (giveaway_id, prize)."""
        return await self._fetch(
            "SELECT giveaway_id, prize FROM giveaways WHERE guild_id = ? AND active = ? ORDER BY giveaway_id DESC LIMIT 25", (guild_id, int(active))
        )

    async def async_toggle_giveaway_entry(self, giveaway_id: int, user_id: int) -> tuple[bool, int] | None:
        """Enters or leaves a giveaway. Returns (entered, total entries), or None if it has already ended."""
        def work(conn):
            if not conn.execute("SELECT 1 FROM giveaways WHERE giveaway_id = ? AND active = 1", (giveaway_id,)).fetchone():
                return None
            left = conn.execute("DELETE FROM giveaway_entries WHERE giveaway_id = ? AND user_id = ?", (giveaway_id, user_id)).rowcount > 0
            if not left:
                conn.execute("INSERT INTO giveaway_entries (giveaway_id, user_id) VALUES (?, ?)", (giveaway_id, user_id))
            total = conn.execute("SELECT COUNT(*) FROM giveaway_entries WHERE giveaway_id = ?", (giveaway_id,)).fetchone()[0]
            return not left, total
        return await self._transact(work)

    async def async_get_giveaway_requirement(self, giveaway_id: int) -> int | None:
        row = await self._fetch_one("SELECT required_role_id FROM giveaways WHERE giveaway_id = ?", (giveaway_id,))
        return row[0] if row else None

    async def async_get_giveaway_entries(self, giveaway_id: int) -> list[int]:
        return [row[0] for row in await self._fetch("SELECT user_id FROM giveaway_entries WHERE giveaway_id = ?", (giveaway_id,))]

    async def async_end_giveaway(self, giveaway_id: int) -> bool:
        """Marks a giveaway as ended. Returns False if something else already ended it."""
        return (await self._write("UPDATE giveaways SET active = 0 WHERE giveaway_id = ? AND active = 1", (giveaway_id,))).rowcount > 0

    async def async_reactivate_giveaway(self, giveaway_id: int):
        await self._write("UPDATE giveaways SET active = 1 WHERE giveaway_id = ?", (giveaway_id,))

    async def async_save_giveaway_winners(self, giveaway_id: int, winner_ids: list[int]):
        await self._write("UPDATE giveaways SET winners_json = ? WHERE giveaway_id = ?", (json.dumps(winner_ids), giveaway_id))

    async def async_delete_giveaway(self, giveaway_id: int):
        def work(conn):
            conn.execute("DELETE FROM giveaway_entries WHERE giveaway_id = ?", (giveaway_id,))
            conn.execute("DELETE FROM giveaways WHERE giveaway_id = ?", (giveaway_id,))
        await self._transact(work)

    # --- Role menus ---

    async def async_create_role_menu(self, message_id: int, guild_id: int, channel_id: int, options):
        """options: [(role_id, label, emoji)]"""
        def work(conn):
            conn.execute("INSERT OR REPLACE INTO role_menus (message_id, guild_id, channel_id) VALUES (?, ?, ?)", (message_id, guild_id, channel_id))
            conn.executemany(
                "INSERT OR REPLACE INTO role_menu_options (message_id, role_id, label, emoji) VALUES (?, ?, ?, ?)",
                [(message_id, *option) for option in options]
            )
        await self._transact(work)

    async def async_load_all_role_menus(self) -> dict[int, list[tuple]]:
        """{message_id: [(role_id, label, emoji)]}"""
        menus = {}
        for message_id, *option in await self._fetch("SELECT message_id, role_id, label, emoji FROM role_menu_options ORDER BY rowid"):
            menus.setdefault(message_id, []).append(tuple(option))
        return menus

    # --- Polls ---

    async def async_set_card_poll_message(self, poll_id: int, message_id: int):
        await self._write("UPDATE card_polls SET message_id = ? WHERE poll_id = ?", (message_id, poll_id))

    async def async_stop_card_poll_timer(self, poll_id: int):
        await self._write("UPDATE card_polls SET end_time = NULL WHERE poll_id = ?", (poll_id,))

    async def async_get_due_card_polls(self, now: int):
        return await self._fetch(
            "SELECT poll_id, channel_id, message_id, end_time FROM card_polls WHERE end_time <= ? AND message_id IS NOT NULL", (now,)
        )

    # Polls from before the card design

    async def async_load_all_polls(self):
        return await self._fetch("SELECT message_id, question, options_json FROM polls")

    async def async_cast_poll_vote(self, message_id: int, user_id: int, option_index: int, num_options: int) -> tuple[bool, list[int]]:
        """Votes, moves a vote, or takes it back when clicked twice. Returns (has a vote now, votes per option)."""
        def work(conn):
            row = conn.execute("SELECT option_index FROM poll_votes WHERE message_id = ? AND user_id = ?", (message_id, user_id)).fetchone()
            removing = row is not None and row[0] == option_index
            if removing:
                conn.execute("DELETE FROM poll_votes WHERE message_id = ? AND user_id = ?", (message_id, user_id))
            else:
                conn.execute("INSERT OR REPLACE INTO poll_votes (message_id, user_id, option_index) VALUES (?, ?, ?)", (message_id, user_id, option_index))
            counts = [0] * num_options
            for index, count in conn.execute("SELECT option_index, COUNT(*) FROM poll_votes WHERE message_id = ? GROUP BY option_index", (message_id,)):
                if 0 <= index < num_options:
                    counts[index] = count
            return not removing, counts
        return await self._transact(work)

    # --- Tickets ---

    async def async_create_ticket(self, channel_id: int, guild_id: int, user_id: int):
        await self._write("INSERT OR REPLACE INTO active_tickets (channel_id, guild_id, user_id) VALUES (?, ?, ?)", (channel_id, guild_id, user_id))

    async def async_get_user_ticket(self, guild_id: int, user_id: int) -> int | None:
        row = await self._fetch_one("SELECT channel_id FROM active_tickets WHERE guild_id = ? AND user_id = ?", (guild_id, user_id))
        return row[0] if row else None

    async def async_is_ticket_channel(self, channel_id: int) -> bool:
        return await self._fetch_one("SELECT 1 FROM active_tickets WHERE channel_id = ?", (channel_id,)) is not None

    async def async_delete_ticket(self, channel_id: int):
        await self._write("DELETE FROM active_tickets WHERE channel_id = ?", (channel_id,))

    # --- Temporary voice channels ---

    async def async_add_temp_generator(self, channel_id: int, guild_id: int):
        await self._write("INSERT OR IGNORE INTO temp_voice_generators (channel_id, guild_id) VALUES (?, ?)", (channel_id, guild_id))

    async def async_remove_temp_generator(self, channel_id: int):
        await self._write("DELETE FROM temp_voice_generators WHERE channel_id = ?", (channel_id,))

    async def async_add_temp_voice(self, channel_id: int, guild_id: int, owner_id: int):
        await self._write("INSERT OR REPLACE INTO temp_voice_channels (channel_id, guild_id, owner_id) VALUES (?, ?, ?)", (channel_id, guild_id, owner_id))

    async def async_update_temp_voice_owner(self, channel_id: int, owner_id: int):
        await self._write("UPDATE temp_voice_channels SET owner_id = ? WHERE channel_id = ?", (owner_id, channel_id))

    async def async_delete_temp_voice(self, channel_id: int):
        await self._write("DELETE FROM temp_voice_channels WHERE channel_id = ?", (channel_id,))

    async def async_get_all_temp_voices(self):
        return await self._fetch("SELECT channel_id, guild_id, owner_id FROM temp_voice_channels")

    # --- Reminders ---

    async def async_add_reminder(self, guild_id, user_id, channel_id, message, due_time, interval_seconds, max_active) -> bool:
        """Adds a reminder unless the user already has max_active of them. Returns whether it was added."""
        cursor = await self._write(
            "INSERT INTO reminders (guild_id, user_id, channel_id, message, due_time, interval_seconds) "
            "SELECT ?, ?, ?, ?, ?, ? WHERE (SELECT COUNT(*) FROM reminders WHERE user_id = ?) < ?",
            (guild_id, user_id, channel_id, message, due_time, interval_seconds, user_id, max_active)
        )
        return cursor.rowcount > 0

    async def async_get_user_reminders(self, user_id: int):
        return await self._fetch(
            "SELECT reminder_id, message, due_time, COALESCE(interval_seconds, 0) FROM reminders WHERE user_id = ? ORDER BY due_time", (user_id,)
        )

    async def async_cancel_user_reminder(self, reminder_id: int, user_id: int) -> bool:
        """Deletes a reminder only if it belongs to user_id. Returns whether one was deleted."""
        return (await self._write("DELETE FROM reminders WHERE reminder_id = ? AND user_id = ?", (reminder_id, user_id))).rowcount > 0

    async def async_get_due_reminders(self, now: int):
        return await self._fetch(
            "SELECT reminder_id, guild_id, user_id, channel_id, message, due_time, COALESCE(interval_seconds, 0) FROM reminders WHERE due_time <= ?", (now,)
        )

    async def async_reschedule_reminder(self, reminder_id: int, next_due_time: int):
        await self._write("UPDATE reminders SET due_time = ? WHERE reminder_id = ?", (next_due_time, reminder_id))

    async def async_delete_reminder(self, reminder_id: int):
        await self._write("DELETE FROM reminders WHERE reminder_id = ?", (reminder_id,))

    # --- Pet & coins ---

    async def async_create_pet(self, user_id: int, pet: dict) -> bool:
        """Returns False if they already have one."""
        cursor = await self._write("INSERT OR IGNORE INTO global_pets (user_id, state_json) VALUES (?, ?)", (user_id, json.dumps(pet)))
        return cursor.rowcount > 0

    async def async_delete_pet(self, user_id: int):
        await self._write("DELETE FROM global_pets WHERE user_id = ?", (user_id,))

    async def async_visit_pet(self, owner_id: int, work, visitor_id: int = None):
        """Runs work(pet, wallet), saves what it changed in both dicts and returns its result. If it raises, nothing changes.

        The wallet is the visitor's, or the owner's if there is none. It has coins, daily_at and streak.
        """
        def visit(found, wallet):
            if owner_id not in found:
                raise LookupError(f"{owner_id} has no pet")
            return work(found[owner_id], wallet)
        return await self.async_visit_pets([owner_id], visit, visitor_id or owner_id)

    async def async_visit_pets(self, owner_ids: list[int] | None, work, payer_id: int = None):
        """Like async_visit_pet, for work({owner: pet}, the payer's wallet or None). Without owners it's everybody's pets."""
        def visit(conn):
            if owner_ids is None:
                rows = conn.execute("SELECT user_id, state_json FROM global_pets").fetchall()
            else:
                rows = [row for owner_id in owner_ids for row in conn.execute("SELECT user_id, state_json FROM global_pets WHERE user_id = ?", (owner_id,))]
            found, wallet = {owner_id: json.loads(state) for owner_id, state in rows}, None
            if payer_id:
                saved = conn.execute("SELECT coins, daily_at, streak FROM global_wallets WHERE user_id = ?", (payer_id,)).fetchone()
                wallet = dict(zip(("coins", "daily_at", "streak"), saved or (0, 0, 0)))
            result = work(found, wallet)
            conn.executemany("UPDATE global_pets SET state_json = ? WHERE user_id = ?", [(json.dumps(pet), owner_id) for owner_id, pet in found.items()])
            if payer_id:
                conn.execute(
                    "INSERT OR REPLACE INTO global_wallets (user_id, coins, daily_at, streak) VALUES (?, ?, ?, ?)",
                    (payer_id, wallet["coins"], wallet["daily_at"], wallet["streak"])
                )
            return result
        return await self._transact(visit)

    async def async_get_pet(self, user_id: int) -> dict | None:
        row = await self._fetch_one("SELECT state_json FROM global_pets WHERE user_id = ?", (user_id,))
        return json.loads(row[0]) if row else None

    async def async_add_coins(self, user_ids, amount: int):
        def work(conn):
            conn.executemany(
                "INSERT INTO global_wallets (user_id, coins) VALUES (?, ?) "
                "ON CONFLICT (user_id) DO UPDATE SET coins = coins + excluded.coins", [(user_id, amount) for user_id in user_ids]
            )
        await self._transact(work)

    async def async_pay(self, payer_id: int, receiver_id: int, amount: int) -> bool:
        """Moves coins between two people. Returns False if the payer doesn't have enough."""
        def work(conn):
            taken = conn.execute(
                "UPDATE global_wallets SET coins = coins - ? WHERE user_id = ? AND coins >= ?", (amount, payer_id, amount)
            ).rowcount
            if taken:
                conn.execute(
                    "INSERT INTO global_wallets (user_id, coins) VALUES (?, ?) "
                    "ON CONFLICT (user_id) DO UPDATE SET coins = coins + excluded.coins", (receiver_id, amount)
                )
            return taken > 0
        return await self._transact(work)

    async def async_get_wallet(self, user_id: int) -> dict:
        row = await self._fetch_one("SELECT coins, daily_at, streak FROM global_wallets WHERE user_id = ?", (user_id,))
        return dict(zip(("coins", "daily_at", "streak"), row or (0, 0, 0)))

    async def async_get_richest(self, limit: int) -> list[tuple[int, int]]:
        """[(user_id, coins)], most coins first."""
        return await self._fetch("SELECT user_id, coins FROM global_wallets WHERE coins > 0 ORDER BY coins DESC, user_id LIMIT ?", (limit,))

    async def async_get_all_pets(self) -> dict[int, dict]:
        return {user_id: json.loads(state) for user_id, state in await self._fetch("SELECT user_id, state_json FROM global_pets")}

    async def async_get_all_coins(self) -> dict[int, int]:
        return dict(await self._fetch("SELECT user_id, coins FROM global_wallets"))

    async def async_set_shop_role(self, guild_id: int, role_id: int, price: int, limit: int) -> bool:
        """Sells a role, or changes its price. Returns False if the shop already has limit other roles."""
        cursor = await self._write(
            "INSERT OR REPLACE INTO shop_roles (guild_id, role_id, price) SELECT ?, ?, ? "
            "WHERE (SELECT COUNT(*) FROM shop_roles WHERE guild_id = ? AND role_id != ?) < ?", (guild_id, role_id, price, guild_id, role_id, limit)
        )
        return cursor.rowcount > 0

    async def async_remove_shop_role(self, guild_id: int, role_id: int) -> bool:
        return (await self._write("DELETE FROM shop_roles WHERE guild_id = ? AND role_id = ?", (guild_id, role_id))).rowcount > 0

    async def async_get_shop_roles(self, guild_id: int) -> dict[int, int]:
        """{role_id: price}"""
        return dict(await self._fetch("SELECT role_id, price FROM shop_roles WHERE guild_id = ? ORDER BY price, role_id", (guild_id,)))

    # --- Pet guilds (cogs/petguilds.py) ---

    async def async_create_pet_guild(self, name: str, user_id: int, price: int, now: int) -> str:
        """Returns what is in the way, "member", "taken" or "poor", or an empty string if it worked."""
        def work(conn):
            if conn.execute("SELECT 1 FROM pet_guild_members WHERE user_id = ?", (user_id,)).fetchone():
                return "member"
            if conn.execute("SELECT 1 FROM pet_guilds WHERE name = ?", (name,)).fetchone():
                return "taken"
            if not conn.execute("UPDATE global_wallets SET coins = coins - ? WHERE user_id = ? AND coins >= ?", (price, user_id, price)).rowcount:
                return "poor"
            guild = conn.execute("INSERT INTO pet_guilds (name, leader_id) VALUES (?, ?)", (name, user_id)).lastrowid
            conn.execute("INSERT INTO pet_guild_members (user_id, pet_guild, joined) VALUES (?, ?, ?)", (user_id, guild, now))
            return ""
        return await self._transact(work)

    async def async_get_pet_guilds(self) -> list[dict]:
        """[{id, name, leader, xp, members: [user IDs, who joined first comes first]}]"""
        guilds = {guild: {"id": guild, "name": name, "leader": leader, "xp": xp, "members": []} for guild, name, leader, xp in await self._fetch("SELECT pet_guild, name, leader_id, xp FROM pet_guilds")}
        for guild, user_id in await self._fetch("SELECT pet_guild, user_id FROM pet_guild_members ORDER BY joined, user_id"):
            if guild in guilds:
                guilds[guild]["members"].append(user_id)
        return list(guilds.values())

    async def async_get_pet_guild(self, *, user_id: int = None, name: str = None) -> dict | None:
        """The guild that someone is in, or the one with this name."""
        return next((guild for guild in await self.async_get_pet_guilds() if (user_id in guild["members"] if user_id else guild["name"].lower() == name.strip().lower())), None)

    async def async_finish_guild_quest(self, guild: int, week: str, quest: int, xp: int):
        """Gives the guild its XP, but only once for each quest."""
        def work(conn):
            if conn.execute("INSERT OR IGNORE INTO pet_guild_quests (pet_guild, week, quest) VALUES (?, ?, ?)", (guild, week, quest)).rowcount:
                conn.execute("UPDATE pet_guilds SET xp = xp + ? WHERE pet_guild = ?", (xp, guild))
        await self._transact(work)

    async def async_get_pet_guild_names(self) -> dict[int, str]:
        return dict(await self._fetch("SELECT pet_guild, name FROM pet_guilds"))

    async def async_rename_pet_guild(self, guild: int, name: str) -> bool:
        """Returns False if another guild has that name."""
        cursor = await self._write("UPDATE pet_guilds SET name = ? WHERE pet_guild = ? AND NOT EXISTS (SELECT 1 FROM pet_guilds WHERE name = ? AND pet_guild != ?)", (name, guild, name, guild))
        return cursor.rowcount > 0

    async def async_invite_to_pet_guild(self, guild: int, user_id: int, now: int):
        await self._write("INSERT OR REPLACE INTO pet_guild_invites (pet_guild, user_id, invited) VALUES (?, ?, ?)", (guild, user_id, now))

    async def async_join_pet_guild(self, guild: int, user_id: int, limit: int, now: int, lasts: int) -> str:
        """Accepts an invitation. Returns what is in the way, "invite", "member" or "full", or an empty string if it worked."""
        def work(conn):
            conn.execute("DELETE FROM pet_guild_invites WHERE invited < ?", (now - lasts,))
            if not conn.execute("SELECT 1 FROM pet_guild_invites JOIN pet_guilds USING (pet_guild) WHERE pet_guild = ? AND user_id = ?", (guild, user_id)).fetchone():
                return "invite"
            if conn.execute("SELECT 1 FROM pet_guild_members WHERE user_id = ?", (user_id,)).fetchone():
                return "member"
            if conn.execute("SELECT COUNT(*) FROM pet_guild_members WHERE pet_guild = ?", (guild,)).fetchone()[0] >= limit:
                return "full"
            conn.execute("INSERT INTO pet_guild_members (user_id, pet_guild, joined) VALUES (?, ?, ?)", (user_id, guild, now))
            conn.execute("DELETE FROM pet_guild_invites WHERE pet_guild = ? AND user_id = ?", (guild, user_id))
            return ""
        return await self._transact(work)

    async def async_leave_pet_guild(self, guild: int, user_id: int):
        """The next person leads if the leader goes, and a guild without people is removed."""
        def work(conn):
            conn.execute("DELETE FROM pet_guild_members WHERE pet_guild = ? AND user_id = ?", (guild, user_id))
            following = conn.execute("SELECT user_id FROM pet_guild_members WHERE pet_guild = ? ORDER BY joined, user_id", (guild,)).fetchone()
            if following:
                conn.execute("UPDATE pet_guilds SET leader_id = ? WHERE pet_guild = ? AND leader_id = ?", (following[0], guild, user_id))
            else:
                conn.execute("DELETE FROM pet_guilds WHERE pet_guild = ?", (guild,))
                conn.execute("DELETE FROM pet_guild_invites WHERE pet_guild = ?", (guild,))
        await self._transact(work)

    # --- The weekend boss (cogs/boss.py) ---

    def _read_bosses(self, conn: sqlite3.Connection, rest: str, params: tuple = ()) -> list[dict]:
        bosses = [dict(zip(("weekend", "species", "health", "ends", "ended"), row)) for row in conn.execute(f"SELECT weekend, species, health, ends, ended FROM bosses {rest}", params)]
        for boss in bosses:
            boss["hits"] = {user_id: hit for user_id, *hit in conn.execute("SELECT user_id, damage, hits, last_at, pet_guild FROM boss_hits WHERE weekend = ?", (boss["weekend"],))}
        return bosses

    async def async_get_open_bosses(self) -> list[dict]:
        return await self._transact(lambda conn: self._read_bosses(conn, "WHERE NOT ended"))

    async def async_get_boss(self, weekend: str = None) -> dict | None:
        """{weekend, species, health, ends, ended, hits: {user: [damage, times, last time, pet guild]}}. The newest one if no weekend is given."""
        bosses = await self._transact(lambda conn: self._read_bosses(conn, "WHERE weekend = ?", (weekend,)) if weekend else self._read_bosses(conn, "ORDER BY weekend DESC LIMIT 1"))
        return bosses[0] if bosses else None

    async def async_start_boss(self, weekend: str, species: str, health: int, ends: int) -> bool:
        """Returns False if that weekend already has one."""
        return (await self._write("INSERT OR IGNORE INTO bosses (weekend, species, health, ends) VALUES (?, ?, ?, ?)", (weekend, species, health, ends))).rowcount > 0

    async def async_hit_boss(self, weekend: str, user_id: int, damage: int, now: int, wait: int) -> tuple[str, int]:
        """Returns ("over", 0), ("rest", when they last attacked) or ("hit", the damage of everybody together)."""
        def work(conn):
            if not conn.execute("SELECT 1 FROM bosses WHERE weekend = ? AND NOT ended AND ends > ?", (weekend, now)).fetchone():
                return "over", 0
            last = conn.execute("SELECT last_at FROM boss_hits WHERE weekend = ? AND user_id = ?", (weekend, user_id)).fetchone()
            if last and now - last[0] < wait:
                return "rest", last[0]
            # The first guild someone fights for counts for the whole weekend, so nobody can hop to the winners
            conn.execute(
                "INSERT INTO boss_hits (weekend, user_id, damage, hits, last_at, pet_guild) VALUES (?, ?, ?, 1, ?, (SELECT pet_guild FROM pet_guild_members WHERE user_id = ?)) "
                "ON CONFLICT (weekend, user_id) DO UPDATE SET damage = damage + excluded.damage, hits = hits + 1, last_at = excluded.last_at, pet_guild = COALESCE(pet_guild, excluded.pet_guild)",
                (weekend, user_id, damage, now, user_id)
            )
            return "hit", conn.execute("SELECT SUM(damage) FROM boss_hits WHERE weekend = ?", (weekend,)).fetchone()[0]
        return await self._transact(work)

    async def async_end_boss(self, weekend: str, reward) -> bool:
        """Runs reward(hits, {user: pet} of who helped, whether it was beaten), which changes the pets and returns {user: coins}.

        Returns False if it already ended, so nobody is rewarded twice.
        """
        def work(conn):
            if not conn.execute("UPDATE bosses SET ended = 1 WHERE weekend = ? AND NOT ended", (weekend,)).rowcount:
                return False
            boss = self._read_bosses(conn, "WHERE weekend = ?", (weekend,))[0]
            pets = {}
            for user_id in boss["hits"]:
                for (state,) in conn.execute("SELECT state_json FROM global_pets WHERE user_id = ?", (user_id,)):
                    pets[user_id] = json.loads(state)
            coins = reward(boss["hits"], pets, sum(hit[0] for hit in boss["hits"].values()) >= boss["health"])
            conn.executemany("UPDATE global_pets SET state_json = ? WHERE user_id = ?", [(json.dumps(pet), user_id) for user_id, pet in pets.items()])
            conn.executemany(
                "INSERT INTO global_wallets (user_id, coins) VALUES (?, ?) ON CONFLICT (user_id) DO UPDATE SET coins = coins + excluded.coins", list(coins.items())
            )
            return True
        return await self._transact(work)

    # --- Messages with buttons (cogs/live.py) ---

    async def async_create_live(self, table: str, state_json: str, idle_since: int | None, **columns) -> int:
        columns = {"state_json": state_json, LIVE_TABLES[table][1]: idle_since, **columns}
        cursor = await self._write(
            f"INSERT INTO {table} ({', '.join(columns)}) VALUES ({', '.join('?' * len(columns))})", tuple(columns.values())
        )
        return cursor.lastrowid

    async def async_load_live(self, table: str, live_id: int, older_than: int) -> str | None:
        """Returns None if it doesn't exist or has been idle since before older_than."""
        key, idle = LIVE_TABLES[table]
        row = await self._fetch_one(f"SELECT state_json FROM {table} WHERE {key} = ? AND ({idle} IS NULL OR {idle} >= ?)", (live_id, older_than))
        return row[0] if row else None

    async def async_save_live(self, table: str, live_id: int, state_json: str, idle_since: int | None):
        key, idle = LIVE_TABLES[table]
        await self._write(f"UPDATE {table} SET state_json = ?, {idle} = ? WHERE {key} = ?", (state_json, idle_since, live_id))

    async def async_delete_live(self, table: str, live_id: int):
        await self._write(f"DELETE FROM {table} WHERE {LIVE_TABLES[table][0]} = ?", (live_id,))

    async def async_forget_old_live(self, table: str, older_than: int):
        await self._write(f"DELETE FROM {table} WHERE {LIVE_TABLES[table][1]} < ?", (older_than,))
