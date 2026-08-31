import asyncio
import logging
import os

import discord
from discord import app_commands
from discord.ext import commands

from config import load_settings, save_settings
from playlist import get_first_stream

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("RadioBot")

intents = discord.Intents.default()
intents.voice_states = True
intents.guilds = True
intents.members = True


class RadioBot(commands.Bot):
    def __init__(self) -> None:
        super().__init__(command_prefix="!", intents=intents, help_command=None)
        self.settings = load_settings()
        # guild_id -> { "channel_id": int, "playlist": str }
        self.intent: dict[int, dict] = {}
        self._reconnect_tasks: dict[int, asyncio.Task] = {}

    # ---------- admin checks ----------
    def is_admin(self, interaction: discord.Interaction) -> bool:
        user = interaction.user
        if not isinstance(user, discord.Member):
            return False
        if user.guild_permissions.administrator:
            return True
        if user.id in self.settings.get("admin_user_ids", []):
            return True
        role_ids = self.settings.get("admin_role_ids", [])
        if any(r.id in role_ids for r in user.roles):
            return True
        return False

    async def admin_only(self, interaction: discord.Interaction) -> bool:
        allowed = self.is_admin(interaction)
        if not allowed:
            await interaction.response.send_message(
                "You need Administrator permission to use this command.",
                ephemeral=True,
            )
        return allowed

    # ---------- playback ----------
    def _make_source(self, url: str, volume: float) -> discord.FFmpegPCMAudio:
        return discord.FFmpegPCMAudio(
            url,
            executable=self.settings.get("ffmpeg_executable", "ffmpeg"),
            before_options="-reconnect 1 -reconnect_streamed 1 -reconnect_delay_max 5",
            options="-vn",
        )

    async def _start_playing(self, guild_id: int) -> None:
        state = self.intent.get(guild_id)
        if not state:
            return
        vc = self._voice_client(guild_id)
        if not vc:
            return

        stream_url = await get_first_stream(state["playlist"])
        if not stream_url:
            log.warning("Could not resolve a stream from the playlist for guild %s", guild_id)
            await self._announce(guild_id, "Could not resolve a stream from the current playlist link.")
            return

        source = self._make_source(stream_url, self.settings.get("volume", 50) / 100)
        source.volume = self.settings.get("volume", 50) / 100

        def after_playing(error):
            if not self.intent.get(guild_id):
                return
            if error:
                log.warning("Stream ended with error in guild %s: %s", guild_id, error)
            # Reconnect/replay if we still intend to be playing.
            asyncio.create_task(self._retry_stream(guild_id))

        if vc.is_playing():
            vc.stop()
        vc.play(source, after=after_playing)
        log.info("Started playing in guild %s", guild_id)

    async def _retry_stream(self, guild_id: int, delay: float = 3.0) -> None:
        if not self.intent.get(guild_id):
            return
        vc = self._voice_client(guild_id)
        if not vc or not vc.is_connected():
            return
        # Avoid stacking overlapping replays.
        await asyncio.sleep(delay)
        if self.intent.get(guild_id) and (not vc.is_playing()):
            await self._start_playing(guild_id)

    def _voice_client(self, guild_id: int) -> discord.VoiceClient | None:
        guild = self.get_guild(guild_id)
        if not guild:
            return None
        return guild.voice_client

    async def _announce(self, guild_id: int, message: str) -> None:
        state = self.intent.get(guild_id)
        if not state or "text_channel_id" not in state:
            return
        ch = self.get_channel(state["text_channel_id"])
        if ch:
            try:
                await ch.send(message)
            except discord.HTTPException:
                pass

    async def _connect_and_play(self, interaction: discord.Interaction, channel: discord.VoiceChannel) -> None:
        playlist = self.settings.get("playlist_url")
        if not playlist:
            await interaction.response.send_message(
                "No playlist link is configured. An admin must set one with `/setplaylist`.",
                ephemeral=True,
            )
            return

        self.intent[interaction.guild_id] = {
            "channel_id": channel.id,
            "text_channel_id": interaction.channel_id,
            "playlist": playlist,
        }

        await interaction.response.send_message(f"Connecting to {channel.mention} and starting the radio...")
        vc = await channel.connect()
        await self._start_playing(interaction.guild_id)

    # ---------- events ----------
    async def setup_hook(self) -> None:
        await self.tree.sync()
        log.info("Slash commands synced.")

    async def on_voice_state_update(
        self,
        member: discord.Member,
        before: discord.VoiceState,
        after: discord.VoiceState,
    ) -> None:
        if member.id == self.user.id:
            # Bot was disconnected/moved.
            if before.channel and not after.channel:
                guild_id = before.channel.guild.id
                # If 24/7 mode is on and we intended to play, reconnect.
                state = self.intent.get(guild_id)
                if self.settings.get("stay_24_7") and state:
                    ch = self.get_channel(state["channel_id"])
                    if isinstance(ch, discord.VoiceChannel):
                        log.info("24/7 mode: reconnecting to %s", ch)
                        try:
                            await ch.connect()
                            await self._start_playing(guild_id)
                        except discord.ClientException:
                            pass
            return

        # Auto-leave when alone (and not in 24/7 mode).
        if not self.settings.get("stay_24_7") and self.settings.get("auto_leave_when_empty"):
            guild = member.guild
            vc = guild.voice_client
            if vc and vc.channel:
                non_bots = [m for m in vc.channel.members if not m.bot]
                if len(non_bots) == 0:
                    log.info("Channel empty, leaving guild %s", guild.id)
                    self.intent.pop(guild.id, None)
                    await vc.disconnect()


bot = RadioBot()


# ===================== Commands =====================

@bot.tree.command(name="join", description="Join your voice channel and start the radio.")
async def join(interaction: discord.Interaction):
    if not interaction.guild_id:
        return
    member = interaction.user
    if not isinstance(member, discord.Member) or not member.voice or not member.voice.channel:
        await interaction.response.send_message("You must be in a voice channel first.", ephemeral=True)
        return
    vc = interaction.guild.voice_client
    if vc and vc.is_connected():
        await interaction.response.send_message("I'm already connected. Use `/leave` first if you want to move.", ephemeral=True)
        return
    await bot._connect_and_play(interaction, member.voice.channel)


@bot.tree.command(name="leave", description="Disconnect the bot from the voice channel.")
async def leave(interaction: discord.Interaction):
    if not interaction.guild_id:
        return
    vc = interaction.guild.voice_client
    if not vc or not vc.is_connected():
        await interaction.response.send_message("I'm not connected to any voice channel.", ephemeral=True)
        return
    bot.intent.pop(interaction.guild_id, None)
    await vc.disconnect()
    await interaction.response.send_message("Disconnected.")


@bot.tree.command(name="volume", description="Set the playback volume (0-100).")
@app_commands.describe(percent="Volume from 0 to 100")
async def volume(interaction: discord.Interaction, percent: int):
    if not interaction.guild_id:
        return
    percent = max(0, min(100, percent))
    bot.settings["volume"] = percent
    save_settings(bot.settings)

    vc = interaction.guild.voice_client
    if vc and vc.source:
        try:
            vc.source.volume = percent / 100
        except AttributeError:
            pass

    await interaction.response.send_message(f"Volume set to {percent}%.")


# ---------- Admin-only settings ----------

@bot.tree.command(name="setplaylist", description="[Admin] Set the radio playlist/stream link.")
@app_commands.describe(url="Direct stream or .m3u/.m3u8 playlist URL")
async def setplaylist(interaction: discord.Interaction, url: str):
    if not await bot.admin_only(interaction):
        return
    bot.settings["playlist_url"] = url
    save_settings(bot.settings)
    await interaction.response.send_message(f"Playlist link updated to `{url}`.")

    # If already playing, restart with the new link.
    if interaction.guild_id in bot.intent:
        vc = interaction.guild.voice_client
        if vc and vc.is_connected():
            bot.intent[interaction.guild_id]["playlist"] = url
            await bot._start_playing(interaction.guild_id)


@bot.tree.command(name="setautoleave", description="[Admin] Leave the channel when everyone else leaves.")
@app_commands.describe(enabled="True = leave when empty, False = don't auto-leave")
async def setautoleave(interaction: discord.Interaction, enabled: bool):
    if not await bot.admin_only(interaction):
        return
    bot.settings["auto_leave_when_empty"] = enabled
    save_settings(bot.settings)
    await interaction.response.send_message(f"Auto-leave when empty set to `{enabled}`.")


@bot.tree.command(name="set247", description="[Admin] Stay connected 24/7 and auto-rejoin if disconnected.")
@app_commands.describe(enabled="True = stay 24/7, False = normal behaviour")
async def set247(interaction: discord.Interaction, enabled: bool):
    if not await bot.admin_only(interaction):
        return
    bot.settings["stay_24_7"] = enabled
    save_settings(bot.settings)
    msg = "24/7 mode enabled." if enabled else "24/7 mode disabled."
    if enabled:
        msg += " The bot will reconnect if it gets disconnected."
    await interaction.response.send_message(msg)


@bot.tree.command(name="settings", description="Show the current bot settings.")
async def settings_cmd(interaction: discord.Interaction):
    s = bot.settings
    playlist = s.get("playlist_url") or "(not set)"
    text = (
        f"**RadioBot settings**\n"
        f"Playlist: `{playlist}`\n"
        f"Auto-leave when empty: `{s.get('auto_leave_when_empty')}`\n"
        f"24/7 mode: `{s.get('stay_24_7')}`\n"
        f"Volume: `{s.get('volume')}%`\n"
    )
    await interaction.response.send_message(text, ephemeral=True)


def main() -> None:
    token = os.environ.get("DISCORD_TOKEN")
    if not token:
        try:
            from dotenv import load_dotenv
            load_dotenv()
            token = os.environ.get("DISCORD_TOKEN")
        except ImportError:
            pass
    if not token:
        log.error("DISCORD_TOKEN environment variable not set.")
        return
    bot.run(token)


if __name__ == "__main__":
    main()
