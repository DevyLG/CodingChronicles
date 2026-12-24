import logging
from discord.ext import commands, tasks

log = logging.getLogger("bot.backups")

HOURS_BETWEEN = 24
KEEP = 7

class BackupsCog(commands.Cog):
    """Saves a daily copy of the database in the backups folder and keeps the latest ones."""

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

    @backup_loop.before_loop
    async def before_backup_loop(self):
        await self.bot.wait_until_ready()

async def setup(bot):
    await bot.add_cog(BackupsCog(bot))
