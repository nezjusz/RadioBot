import asyncio
import logging
import os

import discord
from discord import app_commands
from discord.ext import commands

from .config import load_guild, save_guild, load_global
from .playlist import get_first_stream

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("RadioBot")

intents = discord.Intents.default()
intents.voice_states = True
intents.guilds = True
intents.members = True


class RadioBot(commands.Bot):
    def __init__(self) -> None:
        super().__init__(command_prefix="!", intents=intents, help_command=None)
        # guild_id -> { "channel_id": int, "text_channel_id": int, "playlist": str }
        self.intent: dict[int, dict] = {}

    # ---------- per-guild config ----------
    def get_settings(self, guild_id: int) -> dict:
        return load_guild(guild_id)

    def save_settings(self, guild_id: int, settings: dict) -> None:
        save_guild(guild_id, settings)

    # ---------- admin checks ----------
    def is_admin(self, interaction: discord.Interaction) -> bool:
        user = interaction.user
        guild_id = interaction.guild_id
        if guild_id is None or not isinstance(user, discord.Member):
            return False
        if user.guild_permissions.administrator:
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
    def _ffmpeg_exe(self) -> str:
        exe = load_global().get("ffmpeg_executable", "ffmpeg")
        if exe and exe != "ffmpeg":
            return exe
        from shutil import which

        found = which("ffmpeg")
        if found:
            return found
        try:
            import imageio_ffmpeg

            return imageio_ffmpeg.get_ffmpeg_exe()
        except Exception:
            return "ffmpeg"

    def _make_source(self, guild_id: int, url: str, volume: float) -> discord.PCMVolumeTransformer:
        ffmpeg = discord.FFmpegPCMAudio(
            url,
            executable=self._ffmpeg_exe(),
            before_options="-reconnect 1 -reconnect_streamed 1 -reconnect_delay_max 5",
            options="-vn",
        )
        return discord.PCMVolumeTransformer(ffmpeg, volume=volume)

    async def _start_playing(self, guild_id: int) -> None:
        state = self.intent.get(guild_id)
        if not state:
            return
        vc = self._voice_client(guild_id)
        if not vc or not vc.is_connected():
            return

        s = self.get_settings(guild_id)
        stream_url = await get_first_stream(state["playlist"])
        if not stream_url:
            log.warning("Could not resolve a stream from the playlist for guild %s", guild_id)
            await self._announce(guild_id, "Could not resolve a stream from the current playlist link.")
            return

        source = self._make_source(guild_id, stream_url, s.get("volume", 50) / 100)

        def after_playing(error):
            if not self.intent.get(guild_id):
                return
            if error:
                log.warning("Stream ended with error in guild %s: %s", guild_id, error)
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
        await asyncio.sleep(delay)
        # Only resume if the channel currently has listeners.
        if self.intent.get(guild_id) and not vc.is_playing():
            channel = vc.channel
            non_bots = [m for m in channel.members if not m.bot]
            if len(non_bots) > 0:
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

    async def _apply_presence(self, guild_id: int) -> None:
        """Mute + stop the stream when the channel is empty; unmute + play when
        someone is present. The bot stays connected and is always self-deafened."""
        state = self.intent.get(guild_id)
        if not state:
            return
        vc = self._voice_client(guild_id)
        if not vc or not vc.is_connected():
            return

        channel = vc.channel
        non_bots = [m for m in channel.members if not m.bot]
        empty = len(non_bots) == 0

        # Always self-deafen; self-mute only while the channel is empty.
        try:
            await vc.guild.change_voice_state(channel=channel, self_deaf=True, self_mute=empty)
        except discord.HTTPException:
            pass

        if empty:
            if vc.is_playing():
                vc.stop()
            if self.get_settings(guild_id).get("stay", True):
                log.info("Channel empty in guild %s: muted and stream stopped, staying connected.", guild_id)
            else:
                self.intent.pop(guild_id, None)
                await vc.disconnect()
                log.info("Channel empty in guild %s: leaving (stay disabled).", guild_id)
        else:
            if not vc.is_playing():
                await self._start_playing(guild_id)

    async def _connect_and_play(self, interaction: discord.Interaction, channel: discord.VoiceChannel) -> None:
        guild_id = interaction.guild_id
        s = self.get_settings(guild_id)
        playlist = s.get("playlist_url")
        if not playlist:
            await interaction.response.send_message(
                "No playlist link is configured. An admin must set one with `/setplaylist`.",
                ephemeral=True,
            )
            return

        self.intent[guild_id] = {
            "channel_id": channel.id,
            "text_channel_id": interaction.channel_id,
            "playlist": playlist,
        }

        await interaction.response.send_message(f"Connecting to {channel.mention} and starting the radio...")
        # Always join self-deafened; presence (mute/play) is set by _apply_presence.
        await channel.connect(self_deaf=True)
        await self._apply_presence(guild_id)

    # ---------- events ----------
    async def setup_hook(self) -> None:
        await self.tree.sync()
        log.info("Slash commands synced.")

    async def on_ready(self) -> None:
        perms = discord.Permissions(
            view_channel=True,
            send_messages=True,
            embed_links=True,
            read_message_history=True,
            connect=True,
            speak=True,
            use_voice_activation=True,
        )
        client_id = self.application.id if self.application else None
        if client_id:
            invite = (
                "https://discord.com/oauth2/authorize"
                f"?client_id={client_id}"
                "&scope=bot%20applications.commands"
                f"&permissions={perms.value}"
            )
            log.info("Bot is ready. Invite link:\n%s", invite)
        else:
            log.info("Bot is ready (application id unavailable for invite link).")

    async def on_voice_state_update(
        self,
        member: discord.Member,
        before: discord.VoiceState,
        after: discord.VoiceState,
    ) -> None:
        if member.id == self.user.id:
            # Bot was disconnected/kicked: drop the radio intent, do not auto-rejoin.
            if before.channel and not after.channel:
                self.intent.pop(before.channel.guild.id, None)
            return

        # React to occupancy changes in the channel the bot is currently in.
        guild = member.guild
        vc = guild.voice_client
        if not vc or not vc.channel or not self.intent.get(guild.id):
            return
        if before.channel == vc.channel or after.channel == vc.channel:
            await self._apply_presence(guild.id)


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
        await interaction.response.send_message(
            "I'm already connected. Use `/leave` first if you want to move.", ephemeral=True
        )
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
    s = bot.get_settings(interaction.guild_id)
    s["volume"] = percent
    bot.save_settings(interaction.guild_id, s)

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
    guild_id = interaction.guild_id
    s = bot.get_settings(guild_id)
    s["playlist_url"] = url
    bot.save_settings(guild_id, s)

    if guild_id in bot.intent:
        bot.intent[guild_id]["playlist"] = url
        vc = interaction.guild.voice_client
        if vc and vc.is_connected():
            channel = vc.channel
            non_bots = [m for m in channel.members if not m.bot]
            if len(non_bots) > 0:
                if vc.is_playing():
                    vc.stop()
                await bot._start_playing(guild_id)

    await interaction.response.send_message(f"Playlist link updated to `{url}`.")


@bot.tree.command(name="settings", description="Show the current bot settings.")
async def settings_cmd(interaction: discord.Interaction):
    if not interaction.guild_id:
        return
    s = bot.get_settings(interaction.guild_id)
    playlist = s.get("playlist_url") or "(not set)"
    text = (
        f"**RadioBot settings**\n"
        f"Playlist: `{playlist}`\n"
        f"Volume: `{s.get('volume')}%`\n"
        f"Stay in VC when empty: `{s.get('stay', True)}`\n"
    )
    await interaction.response.send_message(text, ephemeral=True)


@bot.tree.command(name="stay", description="Toggle whether the bot stays in VC or leaves when empty.")
@app_commands.describe(mode="true = stay connected when empty, false = leave when empty (omit to toggle)")
@app_commands.choices(mode=[
    app_commands.Choice(name="true", value="true"),
    app_commands.Choice(name="false", value="false"),
])
async def stay_cmd(interaction: discord.Interaction, mode: str | None = None):
    if not interaction.guild_id:
        return
    if not await bot.admin_only(interaction):
        return
    s = bot.get_settings(interaction.guild_id)
    s["stay"] = not s.get("stay", True) if mode is None else (mode == "true")
    bot.save_settings(interaction.guild_id, s)

    if not s["stay"]:
        vc = interaction.guild.voice_client
        if vc and vc.is_connected():
            channel = vc.channel
            non_bots = [m for m in channel.members if not m.bot]
            if len(non_bots) == 0:
                bot.intent.pop(interaction.guild_id, None)
                await vc.disconnect()

    state = "stay connected" if s["stay"] else "leave when empty"
    await interaction.response.send_message(f"Bot will now **{state}** when the voice channel is empty.")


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
