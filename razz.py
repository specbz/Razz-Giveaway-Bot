#RAZZ GIVEAWAY BOT
#cmds
#/gcreate (modal)
#/gstart quick command
#/gend to immediately end a giveaway
#gdelete to delete a giveaway
#/glist to show active giveaways
#/greroll to reroll winners
#/gsettings show/set color/set emoji
#button-based entry ("enter gw")
#persistent JSON storage (gw.json, settings.json)
#background task to auto-end giveaways and post winners

import discord
from discord import app_commands
from discord.ext import commands, tasks
import asyncio
import random
import datetime
import json
import os
import re

#config/ntents
intents = discord.Intents.default()
intents.members = True
intents.message_content = True

bot = commands.Bot(command_prefix="/", intents=intents)
tree = bot.tree

DATA_DIR = "./data"
GIVEAWAYS_FILE = os.path.join(DATA_DIR, "giveaways.json")
SETTINGS_FILE = os.path.join(DATA_DIR, "settings.json")

os.makedirs(DATA_DIR, exist_ok=True)

#pss
def load_json(path, default):
    if os.path.exists(path):
        try:
            with open(path, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            return default
    return default

def save_json(path, obj):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=2, default=str)

# load on startup
giveaways = load_json(GIVEAWAYS_FILE, {})
settings = load_json(SETTINGS_FILE, {})

# ---------------------------
# Utility functions
# ---------------------------
DURATION_RE = re.compile(r"^(\d+)(s|m|h|d)?$")

def parse_duration(duration_str: str) -> int:
    # accepts formats like: 30s, 3m, 2h, 1d or just seconds "30"
    match = DURATION_RE.match(duration_str.strip().lower())
    if not match:
        raise ValueError("Invalid duration format. Use examples like 30s, 3m, 2h, or 1d.")
    val = int(match.group(1))
    unit = match.group(2) or "s"
    if unit == "s":
        return val
    if unit == "m":
        return val * 60
    if unit == "h":
        return val * 3600
    if unit == "d":
        return val * 86400
    return val


def get_guild_settings(guild_id: str):
    if str(guild_id) not in settings:
        settings[str(guild_id)] = {"color": 0x5865F2, "emoji": "🎉"}
        save_json(SETTINGS_FILE, settings)
    return settings[str(guild_id)]


def new_gid() -> str:
    # simple incremental ID
    if giveaways:
        max_id = max(int(x) for x in giveaways.keys())
        return str(max_id + 1)
    return "1"

# ---------------------------
# UI: Enter Button View
# ---------------------------
class EnterView(discord.ui.View):
    def __init__(self, gid: str, timeout=None):
        super().__init__(timeout=timeout)
        self.gid = gid

    @discord.ui.button(label="", style=discord.ButtonStyle.primary, custom_id="enter_giveaway")
    async def enter_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        gid = self.gid
        g = giveaways.get(gid)
        if not g:
            await interaction.response.send_message("This giveaway no longer exists.", ephemeral=True)
            return
        user_id = str(interaction.user.id)
        if user_id in g.get("entries", []):
            await interaction.response.send_message("You have already entered.", ephemeral=True)
            return
        g.setdefault("entries", []).append(user_id)
        save_json(GIVEAWAYS_FILE, giveaways)

        # update embed entries count
        try:
            guild = bot.get_guild(g["guild"])
            channel = guild.get_channel(g["channel"])
            msg = await channel.fetch_message(g["message"])
            embed = msg.embeds[0]
            # rebuild embed with updated entries count
            embed_dict = embed.to_dict()
            # entries field assumed to be 3rd field; safer to search by name
            for f in embed_dict.get("fields", []):
                if f.get("name") == "Entries:":
                    f["value"] = str(len(g.get("entries", [])))
            await msg.edit(embed=discord.Embed.from_dict(embed_dict), view=self)
        except Exception:
            pass

        await interaction.response.send_message("You joined the giveaway!", ephemeral=True)

# ---------------------------
# Modal for /gcreate
# ---------------------------
class GiveawayCreateModal(discord.ui.Modal, title="Create a Giveaway"):
    duration = discord.ui.TextInput(label="Duration", placeholder="Ex: 10m or 30s", required=True)
    winners = discord.ui.TextInput(label="Number of Winners", default="1", required=True)
    prize = discord.ui.TextInput(label="Prize", placeholder="Ex: Steam Code", required=True)
    description = discord.ui.TextInput(label="Description", style=discord.TextStyle.paragraph, required=False)

    async def on_submit(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True)
        try:
            seconds = parse_duration(str(self.duration))
        except Exception as e:
            await interaction.followup.send(f"Error parsing duration: {e}")
            return

        try:
            winners_n = max(1, int(str(self.winners)))
        except Exception:
            await interaction.followup.send("Invalid number of winners.")
            return

        gid = new_gid()
        host = interaction.user
        guild_id = str(interaction.guild.id)
        channel_id = str(interaction.channel.id)

        end_time = (discord.utils.utcnow() + datetime.timedelta(seconds=seconds)).timestamp()


        giveaways[gid] = {
            "id": gid,
            "host": str(host.id),
            "guild": int(guild_id),
            "channel": int(channel_id),
            "message": None,
            "prize": str(self.prize),
            "desc": str(self.description) if self.description else "",
            "entries": [],
            "winners_count": winners_n,
            "end_time": end_time,
            "ended": False,
            "winners": []
        }
        save_json(GIVEAWAYS_FILE, giveaways)

        s = get_guild_settings(guild_id)
        color = s.get("color", 0x5865F2)
        emoji = s.get("emoji", "🎉")

        embed = discord.Embed(title=str(self.prize), description=str(self.description) if self.description else "",
                              color=color)
        remaining = seconds
        # human friendly end
        end_dt = datetime.datetime.utcfromtimestamp(end_time)
        embed.add_field(name="Ends:", value=f"in {self.duration} ({end_dt.strftime('%d %B %Y %H:%M UTC')})", inline=False)
        embed.add_field(name="Hosted by:", value=host.mention, inline=True)
        embed.add_field(name="Entries:", value="0", inline=True)
        embed.add_field(name="Winners:", value=str(winners_n), inline=True)
        embed.set_footer(text=datetime.datetime.utcnow().strftime("Today at %H:%M UTC"))

        view = EnterView(gid)
        # set button label to emoji
        view.children[0].label = emoji

        try:
            message = await interaction.channel.send(embed=embed, view=view)
            giveaways[gid]["message"] = message.id
            giveaways[gid]["channel"] = interaction.channel.id
            save_json(GIVEAWAYS_FILE, giveaways)
            await interaction.followup.send(f"Giveaway created with ID {gid}.", ephemeral=True)
        except Exception as e:
            await interaction.followup.send(f"Failed to create giveaway message: {e}")

# ---------------------------
# Background task: check endings
# ---------------------------
@tasks.loop(seconds=5)
async def check_endings():
    now = datetime.datetime.utcnow().timestamp()
    to_end = []
    for gid, g in list(giveaways.items()):
        if not g.get("ended") and g.get("end_time") and g.get("end_time") <= now:
            to_end.append(gid)
    for gid in to_end:
        await end_giveaway(gid)

async def end_giveaway(gid: str):
    g = giveaways.get(gid)
    if not g or g.get("ended"):
        return
    g["ended"] = True
    entries = list(dict.fromkeys(g.get("entries", [])))  # dedupe keep order
    winners = []
    if entries:
        if len(entries) <= g["winners_count"]:
            winners = entries
        else:
            winners = random.sample(entries, k=g["winners_count"])
    g["winners"] = winners
    save_json(GIVEAWAYS_FILE, giveaways)

    # announce in channel and edit embed
    try:
        guild = bot.get_guild(g["guild"])
        if not guild:
            return
        channel = guild.get_channel(g["channel"])
        if not channel:
            return
        msg = await channel.fetch_message(g["message"]) if g.get("message") else None

        winner_mentions = ", ".join([f"<@{w}>" for w in winners]) if winners else "No winners (no entries)"

        s = get_guild_settings(str(g["guild"]))
        color = s.get("color", 0x5865F2)

        embed = discord.Embed(title=g.get("prize"), description=g.get("desc", ""), color=color)
        end_dt = datetime.datetime.utcfromtimestamp(g.get("end_time"))
        embed.add_field(name="Ended:", value=end_dt.strftime('%d %B %Y %H:%M UTC'))
        embed.add_field(name="Hosted by:", value=f"<@{g.get('host')}")
        embed.add_field(name="Entries:", value=str(len(entries)))
        embed.add_field(name="Winners:", value=str(len(winners)))
        embed.add_field(name="Winner(s):", value=winner_mentions, inline=False)
        embed.set_footer(text="Giveaway ended")

        if msg:
            try:
                await msg.edit(embed=embed, view=None)
            except Exception:
                pass
        await channel.send(embed=embed)
    except Exception:
        pass

# ---------------------------
# Slash commands
# ---------------------------
@tree.command(name="gcreate", description="Create a giveaway (opens a modal)")
async def gcreate(interaction: discord.Interaction):
    await interaction.response.send_modal(GiveawayCreateModal())

@tree.command(name="gstart", description="Start a quick giveaway: /gstart <duration> <winners> <prize>")
async def gstart(interaction: discord.Interaction, duration: str, winners: int, prize: str):
    await interaction.response.defer(ephemeral=True)
    # reuse modal code logically
    try:
        seconds = parse_duration(duration)
    except Exception as e:
        await interaction.followup.send(f"Error parsing duration: {e}")
        return
    gid = new_gid()
    end_time = (datetime.datetime.utcnow() + datetime.timedelta(seconds=seconds)).timestamp()
    giveaways[gid] = {
        "id": gid,
        "host": str(interaction.user.id),
        "guild": interaction.guild.id,
        "channel": interaction.channel.id,
        "message": None,
        "prize": prize,
        "desc": "",
        "entries": [],
        "winners_count": max(1, int(winners)),
        "end_time": end_time,
        "ended": False,
        "winners": []
    }
    save_json(GIVEAWAYS_FILE, giveaways)

    s = get_guild_settings(str(interaction.guild.id))
    color = s.get("color", 0x5865F2)
    emoji = s.get("emoji", "🎉")

    embed = discord.Embed(title=prize, description="", color=color)
    end_dt = datetime.datetime.utcfromtimestamp(end_time)
    embed.add_field(name="Ends:", value=f"in {duration} ({end_dt.strftime('%d %B %Y %H:%M UTC')})", inline=False)
    embed.add_field(name="Hosted by:", value=interaction.user.mention, inline=True)
    embed.add_field(name="Entries:", value="0", inline=True)
    embed.add_field(name="Winners:", value=str(winners), inline=True)
    embed.set_footer(text=datetime.datetime.utcnow().strftime("Today at %H:%M UTC"))

    view = EnterView(gid)
    view.children[0].label = emoji

    try:
        message = await interaction.channel.send(embed=embed, view=view)
        giveaways[gid]["message"] = message.id
        save_json(GIVEAWAYS_FILE, giveaways)
        await interaction.followup.send(f"Giveaway started with ID {gid}.", ephemeral=True)
    except Exception as e:
        await interaction.followup.send(f"Failed to send giveaway message: {e}")

@tree.command(name="gend", description="End a giveaway immediately by ID")
async def gend(interaction: discord.Interaction, gid: str):
    g = giveaways.get(gid)
    if not g:
        await interaction.response.send_message("Giveaway not found.", ephemeral=True)
        return
    if g.get("ended"):
        await interaction.response.send_message("Giveaway already ended.", ephemeral=True)
        return
    await interaction.response.send_message(f"Ending giveaway {gid}...")
    await end_giveaway(gid)

@tree.command(name="gdelete", description="Delete a giveaway by ID (no winners)")
async def gdelete(interaction: discord.Interaction, gid: str):
    g = giveaways.get(gid)
    if not g:
        await interaction.response.send_message("Giveaway not found.", ephemeral=True)
        return
    try:
        # try to remove message
        guild = bot.get_guild(g["guild"])
        if guild:
            channel = guild.get_channel(g["channel"])
            if channel:
                msg = await channel.fetch_message(g["message"]) if g.get("message") else None
                if msg:
                    await msg.delete()
    except Exception:
        pass
    giveaways.pop(gid, None)
    save_json(GIVEAWAYS_FILE, giveaways)
    await interaction.response.send_message(f"Giveaway {gid} deleted.", ephemeral=True)

@tree.command(name="glist", description="List active giveaways in this server")
async def glist(interaction: discord.Interaction):
    guild_id = str(interaction.guild.id)
    embed = discord.Embed(title="Active Giveaways", color=0x2F3136)
    count = 0
    for gid, g in giveaways.items():
        if str(g.get("guild")) != guild_id or g.get("ended"):
            continue
        count += 1
        end_dt = datetime.datetime.utcfromtimestamp(g.get("end_time"))
        embed.add_field(name=f"ID {gid} — {g.get('prize')}", value=f"Ends: {end_dt.strftime('%d %b %Y %H:%M UTC')}\nHosted by: <@{g.get('host')}>\nEntries: {len(g.get('entries', []))} | Winners: {g.get('winners_count')}", inline=False)
    if count == 0:
        embed.description = "No active giveaways."
    await interaction.response.send_message(embed=embed, ephemeral=True)

@tree.command(name="greroll", description="Reroll winners for a giveaway")
async def greroll(interaction: discord.Interaction, gid: str):
    g = giveaways.get(gid)
    if not g:
        await interaction.response.send_message("Giveaway not found.", ephemeral=True)
        return
    if not g.get("entries"):
        await interaction.response.send_message("No entries to pick from.", ephemeral=True)
        return
    entries = list(dict.fromkeys(g.get("entries", [])))
    if len(entries) < 1:
        await interaction.response.send_message("Not enough entries.", ephemeral=True)
        return
    winners = []
    if len(entries) <= g["winners_count"]:
        winners = entries
    else:
        winners = random.sample(entries, k=g["winners_count"])
    g["winners"] = winners
    save_json(GIVEAWAYS_FILE, giveaways)

    winner_mentions = ", ".join([f"<@{w}>" for w in winners]) if winners else "No winners"
    await interaction.response.send_message(f"New winner(s): {winner_mentions}")

# Settings: show / set color / set emoji
@tree.command(name="gsettings", description="Show server giveaway settings")
async def gsettings(interaction: discord.Interaction):
    s = get_guild_settings(str(interaction.guild.id))
    await interaction.response.send_message(f"Color: {hex(s['color'])}, Emoji: {s['emoji']}", ephemeral=True)

@tree.command(name="setcolor", description="Set giveaway embed color (hex, e.g. #5865F2)")
async def setcolor(interaction: discord.Interaction, hex_code: str):
    try:
        c = int(hex_code.replace("#", ""), 16)
    except Exception:
        await interaction.response.send_message("Invalid hex color.", ephemeral=True)
        return
    settings[str(interaction.guild.id)] = settings.get(str(interaction.guild.id), {})
    settings[str(interaction.guild.id)]["color"] = c
    save_json(SETTINGS_FILE, settings)
    await interaction.response.send_message(f"Color updated to {hex_code}", ephemeral=True)

@tree.command(name="setemoji", description="Set the button emoji/text for giveaways")
async def setemoji(interaction: discord.Interaction, emoji: str):
    settings[str(interaction.guild.id)] = settings.get(str(interaction.guild.id), {})
    settings[str(interaction.guild.id)]["emoji"] = emoji
    save_json(SETTINGS_FILE, settings)
    await interaction.response.send_message(f"Emoji updated to {emoji}", ephemeral=True)

# ---------------------------
# Bot events
# ---------------------------
@bot.event
async def on_ready():
    try:
        await tree.sync()
        print(f"Logged in as {bot.user} — synced commands")
        if not check_endings.is_running():
            check_endings.start()
    except Exception as e:
        print(f"Error during startup: {e}")

# ---------------------------
# Run: remember to set your token via environment variable BOT_TOKEN
# ---------------------------
if __name__ == "__main__":
    TOKEN = os.getenv("BOT_TOKEN")
    if not TOKEN:
        print("Please set BOT_TOKEN environment variable and restart.")
    else:
        bot.run(TOKEN)

# END