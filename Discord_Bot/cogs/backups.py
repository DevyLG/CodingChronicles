import logging
from discord.ext import commands, tasks

log = logging.getLogger("bot.backups")

HOURS_BETWEEN = 24
KEEP = 7
LIVE_FEATURES = ("cogs.squads", "cogs.tournament", "cogs.polls")

class BackupsCog(commands.Cog):
    """Saves a daily copy of the database in the backups folder and keeps the latest ones. Also clears out old squads, tournaments and polls."""

    def __init__(self, bot):
        self.bot = bot

    async def cog_load(self):
        self.backup_loop.start()

    async def cog_unload(self):
        self.backup_loop.cancel()

    # Checks more often than it saves, so restarts neither skip a day nor add extra copies
    @tasks.loop(hours=1)
    async def backup_loop(self):
        try:
            name = await self.bot.db.async_backup(HOURS_BETWEEN * 3600, KEEP)
            if name:
                log.info("Saved database backup %s", name)
        except Exception:
            log.exception("Could not back up the database; trying again in an hour")

        for feature in LIVE_FEATURES:
            try:
                if extension := self.bot.extensions.get(feature):
                    await extension.live.forget_old(self.bot.db)
            except Exception:
                log.exception("Could not clear out old messages of %s", feature)

    @backup_loop.before_loop
    async def before_backup_loop(self):
        await self.bot.wait_until_ready()

async def setup(bot):
    await bot.add_cog(BackupsCog(bot))
