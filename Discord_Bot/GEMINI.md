# Discord Bot Architecture & Coding Rules

## 1. Core Stack & Environment
- **Language & Library**: Python 3.12+ using `discord.py` v2.7.1 (`discord.ext.commands` and `discord.app_commands`).
- **Hosting**: Deployed via CubeCoders AMP (`DevysPython` template) across Windows and Linux.
- **Cross-Platform Constraint**: NEVER add Windows-only dependencies (e.g., `pywin32`, `pyinstaller`) to `requirements.txt`. Always use `os.path.join` paired with `BASE_DIR = os.path.dirname(os.path.abspath(__file__))` for file paths.
- **No Backup Clutter**: Modify files in place. NEVER create `.bak` files or leave temporary scratch scripts in the repository.

## 2. Database & State Management (`db_manager.py` & `main.py`)
- **Single Source of Truth**: All SQLite logic must live inside `DatabaseManager` in `db_manager.py`. Never call `sqlite3.connect()` directly inside a Cog or `main.py`.
- **Non-Blocking I/O**: All database calls from Cogs or async events MUST use `async_*` wrapper methods on `self.bot.db`.
  - **Writes**: Use `self._write(sql, params)` for one statement, or `self._transact(work)` for several that must succeed or fail together. Both take the write lock, run off the event loop and roll back on errors.
  - **Reads**: Use `self._fetch(...)` or `self._fetch_one(...)`.
- **In-Memory Settings**: Settings kept in memory are listed in the tables at the top of `db_manager.py`. Change them only through `bot.add_to`, `remove_from`, `set_value`, `clear_value`, `set_flag`, `toggle_channel_mode`, `set_enforced_name`, `remove_enforced_name` or `set_temp_generator`, which update the database and memory together.
- **Multi-Tenant Scoping**: Every server-specific table and in-memory cache on `MyBot` (`self.bot.<cache>`) MUST be scoped by `guild_id` (e.g., `dict[int, set[int]]` or `PRIMARY KEY (guild_id, ...)`), never global flat sets.
- **Schema Migrations**: Add new tables to `SCHEMA` with `CREATE TABLE IF NOT EXISTS`. Add new columns to existing tables in `_migrate()` with `add_column(...)`.
- **JSON Persistence**: If external JSON files (like `siege_data.json`) are modified, writes must be atomic using `tempfile.NamedTemporaryFile` + `os.replace()` protected by an `asyncio.Lock()`. The feature that uses the file loads and saves it, and never saves over a file it could not read.

## 3. Slash Commands & Permissions (`cogs/`)
- **Cog Structure**: Every feature belongs in its own modular file under `cogs/` with an `async def setup(bot):` entrypoint. Shared code without one (`utils.py`, `logs.py`, `live.py`, `players.py`, `pet_art.py`, `pet_adventure.py`, `pet_boss.py`, `pet_creatures.py`, `pet_play.py`, `pet_rewards.py`) is listed in `NOT_FEATURES` in `main.py`. Do not put `utils.py` logic into a Cog class.
- **One Checkpoint**: `cogs/checkpoint.py` passes every message, edit and new member to the features in a fixed order, and stops at the first one that deals with it. Never add your own `on_message`, `on_raw_message_edit` or `on_member_join` listener to delete, punish or greet: write a method that returns whether it dealt with it, and add it to the lists at the top of that file. Listeners that only watch, like the audit log and raid counting, are fine.
- **Mutes**: All of it lives in `cogs/mutes.py`. Other features use its `mute()` and `unmute()`, which do every step (timeout, voice, timer) and say what worked, and `bot.is_muted()`.
- **Context Decorators**: Every `@app_commands.command` MUST explicitly declare install and context scopes:
  - **Server/Moderation commands**:
    `@app_commands.allowed_installs(guilds=True, users=False)`
    `@app_commands.allowed_contexts(guilds=True, dms=False, private_channels=False)`
  - **Portable Utility/Fun commands** (like `/roll`, `/choose`, `/coin`, `/remind`, `/teams`, `/poll`, `/siegeroulette dashboard`):
    `@app_commands.allowed_installs(guilds=True, users=True)`
    `@app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)`
- **Replying in Portable Commands**: They also run in servers and group chats the bot isn't in, where `channel.send`, voice states and the member list don't work. Answer through the interaction (`response` or `followup`), as `cogs/squads.py` and `cogs/polls.py` do.
- **Command Groups**: Discord ignores install and context scopes on subcommands. Declare them on the `GroupCog` class or in `app_commands.Group(...)` as well.
- **Authorization**: Restricted commands must use `@check_is_allowed()` from `cogs.utils` (which validates `bot.dev_id`, `guild.owner_id`, or `bot.bot_admins`), or `@check_is_owner()`, `@check_is_server_admin()` or `@check_is_dev()`. Use checks instead of `if` statements in the command, because `/help` uses them to decide what to show.
- **Who Is Staff**: `bot.is_allowed(interaction)` decides who may use staff commands. `bot.is_staff(guild, user)` decides who automatic protection leaves alone: the owner, bot admins and administrators. Never write your own version.
- **Role Hierarchy Safety**: Any command or button that assigns/removes roles MUST verify:
  1. `not role.is_default() and not role.managed and not role.permissions.administrator`
  2. `role < interaction.guild.me.top_role`
  3. `interaction.user.id == interaction.guild.owner_id or role < interaction.user.top_role`

## 4. UI Views, Modals & Background Tasks
- **Persistent Views**: Any `discord.ui.View` meant to survive bot restarts must set `super().__init__(timeout=None)`, define explicit `custom_id` strings on all buttons, and be registered in `MyBot.register_persistent_views()` in `main.py`. A `DynamicItem` is registered with `bot.add_dynamic_items(...)` in the `setup()` of its own file. Never change the `custom_id` of an existing button, or old messages stop working.
- **Messages Many People Press**: Squads, tournaments and polls are all a `LiveMessage` from `cogs/live.py`, which handles clicks in turn, saving, redrawing, restarts and forgetting old ones. For a new one, subclass it, add its table to `LIVE_TABLES` in `db_manager.py` and its file to `LIVE_FEATURES` in `cogs/backups.py`. Raise `ActionError` to tell someone why an action isn't possible.
- **Poll Bars**: The images in `poll_bars/` are the pieces of the colored bars in `/poll`. The bot uploads missing ones as its own emojis at startup. The names are explained in `cogs/polls.py`. To change an image, give it a new name, because the bot never replaces one it already uploaded.
- **Interaction Timeouts**: If a command or button callback performs database writes, file I/O, or multiple API calls, call `await interaction.response.defer(ephemeral=True)` first and reply via `await interaction.followup.send(...)`.
- **Quiet Chat**: Pet commands answer privately, with a "Show everyone" button (`send_private()` or `ShowButton` in `cogs/live.py`, or a `private` card). Only post for everyone when somebody else has to do or know something, like an invitation, a trade or a gift.
- **Mention Safety**: Whenever sending user-supplied text to a channel, explicitly restrict pings using `discord.AllowedMentions(everyone=False, roles=False)` unless explicitly authorized.
- **Errors**: Use `SafeView` and `SafeModal` from `cogs.utils` so users get an answer when something breaks.
- **Background Loops**: Any `@tasks.loop` inside a Cog must be started in `cog_load()`, cancelled in `cog_unload()`, and include a `@<loop>.before_loop` awaiting `self.bot.wait_until_ready()`.

## 5. Documentation & Housekeeping
- **Help Command Sync**: `/help` is built from the commands' own descriptions, so write those in plain language. Only a new cog needs adding to `HELP_CATEGORIES` in `cogs/general.py`.
- **Backups**: `cogs/backups.py` saves a daily copy of the database in `backups/` and keeps the latest 7. Never commit that folder.
- **Mod Logging**: Use `log_mod_action(...)` for staff actions and `send_log(...)` for automatic alerts, both from `cogs/logs.py`. Everything that posts to a log channel or chooses one goes through that file.
- **Console Output**: Use `logging.getLogger("bot.<feature>")`, never `print()`.
- **Tests**: `python -m pytest` in this folder runs `test_bot.py` against made-up servers. It never uses the real token or database. Add a failing test before fixing a bug.
- **Players**: Who is in a squad or tournament, typed-in names and the Edit Players form live in `cogs/players.py`.
- **Pet and Coins**: The pet's rules and card live in `cogs/pet.py`, everything about coins in `cogs/economy.py`, and the pictures in `cogs/pet_art.py`. Adventures are in `cogs/adventure.py`, with their rules and numbers in `cogs/pet_adventure.py`. How grown up a pet is comes from `STAGES` there: use `stage(state, key)`, because starting over takes the levels but not the stage. Exploring, boosts, crates and quests have their rules in `cogs/pet_rewards.py` and their screens in `cogs/crates.py`. A new key in the saved state gets its first value in `fill_in()` there. Free crates and `/petadmin` (`cogs/petadmin.py`: give, edit and take away pets and coins) are only for the developer, because pets and coins count in every server. The pets are listed in `cogs/pet_creatures.py`, one line each. Add a new one to `EXTRAS`, and a legendary one needs its own power in `SPECIALS_TEXT`; never rename or move one, because the database refers to them. Change the version in `EMOJI_PREFIX` in `adventure.py` when a small picture changes, because the bot never replaces one it already uploaded. Coins and the pet change only inside `db.async_visit_pet(...)`, `async_visit_pets(...)`, `async_add_coins(...)` or `async_pay(...)`, so nobody can spend the same coins twice. Everybody has one team of pets and one wallet for all servers, and earns nothing until they hatch a pet. These commands also work in servers without the bot and in DMs, so `interaction.guild` can be missing there. Only the roles in the shop belong to one server.
- **Games with Pets**: `cogs/pet_play.py` has the rules of fishing, the daily puzzle, the dungeon, battles, trips together, trading, badges and guild quests. The screens are in `cogs/petgames.py` (one person), `cogs/together.py` (two people) and `cogs/petbook.py` (collection, profile and guide). A pet that hatches again becomes an extra one in `copies`, which its owner fuses into a star or trades. A shiny pet has a `*` behind its color: use `is_shiny(...)`, and `shades(...)` in `pet_art.py`. Raise `ActionError` in an `ActionView` to show a message.
- **Pet Guilds and the Boss**: Guilds of 2 to 5 people are in `cogs/petguilds.py`. In code they are "pet guilds", because `guild` means a Discord server. Their weekly quests and levels have their rules in `cogs/pet_play.py`, and each member's state knows the level as `guild`. The weekend boss has its rules in `cogs/pet_boss.py` and its card in `cogs/boss.py`; there is one for all servers. Coinflip and slots are in `cogs/luck.py`, with bot coins only. Show people from other servers with `shown_name(...)` from `cogs/utils.py`.
- **Shared Helpers**: Parse durations, colors and name lists with the helpers in `cogs/utils.py`.
