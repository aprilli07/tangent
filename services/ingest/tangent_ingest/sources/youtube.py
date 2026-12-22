"""YouTube: metadata for videos from a hand-picked list of educational and official channels.

Search allows 100 calls a day, so finding videos for 2,000 concepts that way would take weeks.
Listing a channel's uploads and reading their details costs 2 units per 50 videos out of 10,000 a
day, so this takes the newest `--per-channel` uploads of each channel below (four times that for a few) and
leaves matching them to concepts to the entity linker (task 2.5). Needs YOUTUBE_API_KEY.

YouTube's rules shape what is stored (https://developers.google.com/youtube/terms/developer-policies):
- Only metadata and links, never video files; cards play videos in YouTube's own player.
- Nothing is kept longer than 30 days without a refresh: youtube_refresh.py does that daily.
- No view or like counts, because they may not feed our own scores.

The units spent today are kept in .state/youtube-units.json. A run stops at `--max-units`, below
Google's limit, with its progress saved.

    python -m tangent_ingest youtube [--per-channel 1000] [--max-units 8000] [--only NAME ...] [--dry-run]
"""

from __future__ import annotations

import argparse
import json
import os
import re
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import httpx

from ..connector import STATE_DIR, Connector, Fatal, Page, Skip
from ..models import ContentNode
from ..text import shorten

API = "https://www.googleapis.com/youtube/v3"
MIN_SECONDS = 90  # shorter ones are mostly Shorts and teasers
HOME_REGIONS = {"US", "CA"}

# Channel id → name. Ids, because handles change hands.
LEARN = {
    "UCX6b17PVsYBQ0ip5gyeme-Q": "CrashCourse",
    "UCsooa4yRKGN_zEE8iknghZA": "TED-Ed",
    "UCsXVk37bltHxD1rDPwtNM8Q": "Kurzgesagt – In a Nutshell",
    "UCHnyfMqiRRG1u-2MsSQLbXA": "Veritasium",
    "UC6nSFpj9HTCZ5t-N3Rm3-HA": "Vsauce",
    "UC6107grRI4m0o2-emgoDnAA": "SmarterEveryDay",
    "UCoxcjq-8xIDTYp3uz647V5A": "Numberphile",
    "UC9-y-6csu5WGm29I7JiwpnA": "Computerphile",
    "UCYO_jab_esuFRV4b17AJtAw": "3Blue1Brown",
    "UCUHW94eEFW7hkUMVaZz4eDg": "minutephysics",
    "UCeiYXex_fwgYDonaTcSIk6w": "MinuteEarth",
    "UCZYTClx2T1of7BRZ86-8fow": "SciShow",
    "UCrMePiHCWG4Vwqv3t7W9EFg": "SciShow Space",
    "UC7_gcs09iThXybpVgjHZ_7g": "PBS Space Time",
    "UCH4BNI0-FOK2dMXoFtViWHw": "Be Smart",
    "UCzR-rom72PHN9Zg7RML9EbA": "PBS Eons",
    "UCXgNowiGxwwnLeQ7DXTwXPg": "The Science Asylum",
    "UCtESv1e7ntJaLJYKIO1FoYw": "Periodic Videos",
    "UCo-3ThNQmPmQSQL_L6Lx1_w": "DeepSkyVideos",
    "UCvBqzzvUBLCs8Y7Axb-jZew": "Sixty Symbols",
    "UCFhXFikryT4aFcLkLw2LBLA": "NileRed",
    "UCEIwxahdLz7bap-VDs9h35A": "Steve Mould",
    "UCBa659QWEk1AI4Tg--mrJ2A": "Tom Scott",
    "UCMOqf8ab-42UUQIdVoKwjlQ": "Practical Engineering",
    "UCR1IuLEqb6UEA_zQ81kwXfg": "Real Engineering",
    "UC9RM-iSvTu1uPJb8X5yp3EQ": "Wendover Productions",
    "UCuCkxoKLYO_EQ2GeFtbM_bw": "Half as Interesting",
    "UCgNg3vwj3xt7QOrcIDaHdFg": "PolyMatter",
    "UCP5tjEmvPItGyLhmjdwP7Ww": "RealLifeLore",
    "UCmGSJVG3mCRXVOP4yZrU1Dw": "Johnny Harris",
    "UCLXo7UDZvByw2ixzpQCufnA": "Vox",
    "UCpVm7bg6pXKo1Pr6k5kxG9A": "National Geographic",
    "UCwmZiChSryoWQCZMIQezgTg": "BBC Earth",
    "UCWqPRUsJlZaDp-PVbqEch9g": "Smithsonian Channel",
    "UCLA_DiR1FfKNvjuUpBHmylQ": "NASA",
    "UCMkybZyI_B-xgkLQo_eCQ_w": "American Museum of Natural History",
    "UC7zosc8-0T6Dfyo1bg0w7KA": "Natural History Museum",
    "UCvpQ-l09fCVxJd3urZbxzHg": "The British Museum",
    "UCDlz9C2bhSW6dcVn_PO5mYw": "The Met",
    "UC9CswYtb5rL31CHwyVoyJvQ": "The Museum of Modern Art",
    "UC2isDei-lrNSrgGYE4Np3PA": "Tate",
    "UCrPOgNsUldOtQsTf9Kjlm_A": "The National Gallery",
    "UC3R-xanNgtoa8b7gpVexVlA": "Smarthistory",
    "UCmQThz1OLYt8mb2PU540LOA": "The Art Assignment",
    "UCJkMlOu7faDgqh4PfzbpLdg": "Nerdwriter1",
    "UCjFqcJQXGZ6T6sxyFB-5i6A": "Every Frame a Painting",
    "UCePDFpCr78_qmVtpoB1Axaw": "Great Art Explained",
    "UC4a-Gbdw7vOaccHmFo40b9g": "Khan Academy",
    "UC7IcJI8PUf5Z3zKxnZvTBog": "The School of Life",
    "UC2PA-AKmVpU6NKCGtZq_rKQ": "Philosophy Tube",
    "UCodbH5mUeF-m_BsNueRDjcw": "Overly Sarcastic Productions",
    "UC22BdTgxefuvUivrjesETjg": "History Matters",
    "UCMmaBzfCCwZ2KqaBJjkj0fw": "Kings and Generals",
    "UCvPXiKxH-eH9xq-80vpgmKQ": "Epic History",
    "UCZwU2G-KVl-P-O-B35chZOQ": "History Hit",
    "UCCODtTcd5M1JavPCOr_Uydg": "Extra History",
    "UC4sEmXUuWIFlxRIFBRV6VXQ": "The History Guy: History Deserves to Be Remembered",
    "UCwO-UgquohXwoe7f0e6lMnw": "Invicta",
    "UCqBiWcuTF8IaLH7wBqnihsQ": "toldinstone",
    "UC510QYlOlKNyhy_zdQxnGYw": "Simple History",
    "UC88lvyJe7aHZmcvzvubDFRg": "Timeline - World History Documentaries",
    "UCqoGR_EedlhKDVuWNwYWRbg": "Voices of the Past",
    "UCT6Y5JJPKe_JDMivpKgVXew": "Fall of Civilizations",
    "UCNIuvl7V8zACPpTmmNIqP2A": "OverSimplified",
    "UCEBb1b_L6zDS3xTUrIALZOw": "MIT OpenCourseWare",
    "UC4EY_qnSeAP1xGsh61eOoJA": "YaleCourses",
    "UCAuUUnT6oDeKwE6v1NGQxug": "TED",
    "UCYeF244yNGuFefuFKqxIAXw": "The Royal Institution",
    "UC1t6kKXoBvjdr8m9KJ2Fx7A": "Gresham College",
    "UCvQECJukTDE2i6aCoMnS-Vg": "Big Think",
    "UCftwRNsjfRo08xYE31tkiyw": "WIRED",
    "UCO6nDCimkF79NZRRb8YiDcA": "Storied",
    "UCiB8h9jD2Mlxx96ZFnGDSJw": "PBS Origins",
    "UCwg6_F2hDHYrqbNSGjmar4w": "Animalogic",
    "UC-3SbfTPJsL8fJAPKiVqBLg": "Deep Look",
    "UCVpankR4HtoAVtYnFDUieYA": "Ze Frank",
    "UC9Lp_AA5M2cMGrlvnnIns-g": "Bizarre Beasts",
    "UCBbnbBWJtwsf0jLGUwX5Q3g": "Journey to the Microcosmos",
    "UC1_uAIS3r8Vu6JjXWvastJg": "Mathologer",
    "UCSju5G2aFaWMqn-_0YBtq5A": "Stand-up Maths",
    "UConVfxXodg78Tzh5nNu85Ew": "Welch Labs",
    "UCZ4AMrDcNrfy3X6nsU8-rPg": "Economics Explained",
    "UCCKpicnIwBP3VPxBAZWDeNA": "Money & Macro",
    "UCnkEhPBMZcEO0QGu51fDFDg": "Marginal Revolution University",
    "UCmmPgObSUPw1HL2lq6H4ffA": "Geography Now",
    "UCz1oFxMrgrQ82-276UCOU9w": "Atlas Pro",
    "UC2C_jShtL725hvbm1arSV9w": "CGP Grey",
    "UCpa-Zb0ZcQjTCPP1Dx_1M8Q": "LegalEagle",
    "UCTUtqcDkzw7bisadh6AOx5w": "12tone",
    "UCnkp4xDOwqqJD7sSM3xdUiQ": "Adam Neely",
    "UCz2iUx-Imr6HgDC3zAFpjOw": "David Bennett",
    "UCXkNod_JcH7PleOjwK_8rYQ": "Polyphonic",
    "UCsaGKqPZnGp_7N80hcHySGQ": "Tasting History with Max Miller",
    "UCsP7Bpw36J666Fct5M8u-ZA": "How To Cook That",
    "UCMk_WSPy3EE16aK5HLzCJzw": "NativLang",
    "UCNhX3WQEkraW3VHPyup8jkQ": "Langfocus",
    "UCdp4_l1vPmpN-gDbUwhaRUQ": "Branch Education",
    "UC2bkHVIDjXS7sgrgjFtzOXQ": "engineerguy",
    "UCJ0-OtVpF0wOKEqT2Z1HEtA": "ElectroBOOM",
    "UCy0tKL1T7wFoYcxCe0xjN6Q": "Technology Connections",
    "UCsBjURrPoezykLs9EqgamOA": "Fireship",
    "UCHDr4RtxwA1KqKGwxgdK4Vg": "Computer History Museum",
    "UC1ZBQ-F-yktYD4m5AzM6pww": "Mustard",
    "UC726J5A0LLFRxQ0SZqr2mYQ": "Curious Droid",
    "UCxzC4EngIsMrPmbm6Nxvb-A": "Scott Manley",
    "UC6uKrU_WqJ1R2HMTY3LIx5Q": "Everyday Astronaut",
    "UCw95T_TgbGHhTml4xZ9yIqg": "The Vintage Space",
    "UClnDI2sdehVm1zm_LmUHsjQ": "Biographics",
    "UCHKRfxkMTqiiv4pF99qGKIw": "Geographics",
    "UC0woBco6Dgcxt0h8SwyyOmw": "Megaprojects",
    "UC5zrlRzhT_cFI9zT6uQSijg": "American Experience | PBS",
    "UCjHz5SVHeMT0AViCYZvsGDA": "NOVA PBS Official",
    "UCBA9cAuPy9L5IYYXqOduIvw": "Encyclopaedia Britannica",
    "UCNI0qOojpkhsUtaQ4_2NUhQ": "Osmosis from Elsevier",
    "UCpZ5qUqpW4hW4zdfuBxMSJA": "Mental Floss",
    "UCct9aR7HC79Cv2g-9oDOTLw": "ReligionForBreakfast",
    "UC9dRb4fbJQIbQ3KHJZF_z0g": "Let's Talk Religion",
    "UCoydhtfFSk1fZXNRnkGnneQ": "ESOTERICA",
    "UC-75_Zh-CLF7hN8dM4EGEGA": "British Library",
    "UCbObxjfi3W9YKnDS0PgadNA": "Library of Congress",
    "UCnAsiniI4DF7vAAe7omWWFQ": "US National Archives",
    "UC6n8I1UDTKP1IWjQMg6_TwA": "The B1M",
    "UC0intLFzLaudFG-xAvUEO-A": "Not Just Bikes",
    "UCGc8ZVCsrR3dAuhvUbkbToQ": "City Beautiful",
    "UC-V6odR7HzLCuqjYeowPjLA": "Nobel Prize",
    "UCW39zufHfsuGgpLviKh297Q": "DW Documentary",
    "UC3ScyryU9Oy9Wse3a8OAmYQ": "FRONTLINE PBS | Official",
}
CULTURE = {
    "UCIsbLox_y9dCIMLd8tdC6qg": "Vanity Fair",
    "UCPD_bxCRGpmmeQcbe2kpPaA": "First We Feast",
    "UCb-vZWBeWA5Q2818JmmJiqQ": "Oscars",
    "UCAP57cF-FSjJKzzXg7ntPlQ": "CRITERION",
    "UCi8e0iOVk1fEOogdfu4YgfA": "Rotten Tomatoes Trailers",
    "UCWOA1ZGywLbqmigxE4Qlvuw": "Netflix",
    "UCVTQuK2CaWaTgSsoNkn5AiQ": "HBO",
    "UCjmJDM5pRKbUlVIzDYYWb6g": "Warner Bros.",
    "UCq0OueAsdxH6b8nyAspwViw": "Universal Pictures",
    "UCuPivVjnfNo4mb3Oog_frZg": "A24",
    "UCz97F7dMxBNOfGYu3rx8aCw": "Sony Pictures Entertainment",
    "UC_5niPa-d35gg88HaS7RrIw": "Disney",
    "UCvC4D8onUfXzvjTOM-dBfEA": "Marvel Entertainment",
    "UCZGYJFUizSax-yElQaFDp5Q": "Star Wars",
    "UC4eYXhJI4-7wSWc8UNRwD4A": "NPR Music",
    "UCq4isO8ZYOZfmvGJ-_1UdIA": "GRAMMYS",
    "UC-JblcinswY50lrUdSaRNEg": "Rolling Stone",
    "UCyFZMEnm1il5Wv3a6tPscbA": "Genius",
    "UCCj956IF62FbT7Gouszaj9w": "BBC",
    "UC8-Th83bH_thdKZDJCrn88g": "The Tonight Show Starring Jimmy Fallon",
    "UC4PziMH5MvvsmqM0VCZTy-g": "The Graham Norton Show",
    "UCi7GJNg51C3jgmYTUwqoUXA": "Team Coco",
    "UCqFzWxSCi39LnW1JKFR3efg": "Saturday Night Live",
    "UCsN32BtMd0IoByjJRNF12cw": "60 Minutes",
    "UCVT1tPkR-fUVlO652EcO3ow": "CBS Sunday Morning",
    "UC6ZFN9Tx6xh-skXCuRHCDpQ": "PBS NewsHour",
    "UC16niRr50-MSBwiO3YDb3RA": "BBC News",
    "UC0p5jTq6Xx_DosDFxVXnWaQ": "The Economist",
    "UCmUpllWyvJ2eNCbZcNBJb4Q": "TIFF",
    "UCOzFilLNcgrGzAeECAbUFCQ": "Film at Lincoln Center",
    "UCYrsQFfYdzYVNsKS0gpH1mg": "SAG-AFTRA Foundation",
    "UCgRQHK8Ttr1j9xCEpCAlgbQ": "Variety",
    "UCZ8Sxmkweh65HetaZfR8YuA": "The Hollywood Reporter",
    "UC_vz6SvmIkYs1_H3Wv2SKlg": "IMDb",
    "UCVjsbqKtxkLt7bal4NWRjJQ": "The Take",
    "UCUFoQUaVRt3MVFxqwPUMLCQ": "StudioBinder",
    "UCErSSa3CaP_GJxmFpdjG9Jw": "Lessons from the Screenplay",
    "UCCYX4s1DCn51Hpf1peHS30Q": "Cinema Therapy",
    "UCOpcACMWblDls9Z6GERVi1A": "Screen Junkies",
    "UCiCPv2sV_D3FqMRzzUFA2Fg": "Biography",
    "UC9MAhZQQd9egwWCxrwSIsJQ": "HISTORY",
    "UCRXiA3h1no_PFkb1JCP0yMA": "Vogue",
    "UCqJ-Xo29CKyLTjn6z2XwYAw": "Game Maker's Toolkit",
    "UC0fDG3byEcMtbOqPMymDNbw": "/noclip",
    "UCDVYQ4Zhbm3S2dlz7P1GBDg": "NFL",
    "UCWJ2lWNubArHWmf3FIHbfcQ": "NBA",
    "UCO9a_ryN_l7DIDS-VIt-zmw": "WNBA",
    "UCpcTrCXblq78GZrTUTLWeBw": "FIFA",
    "UCvgfXK4nTYKudb0rFR6noLA": "UFC",
    "UCiWLfSweyRNmLpgEHekhoAg": "ESPN",
    "UCG5qGWdu8nIRZqJ_GgDwQ-w": "Premier League",
    "UCoLrcjPV5PbUrUyXq5mjc_A": "MLB",
    "UCNa8NxMgSm7m4Ii9d4QGk1Q": "Wimbledon",
    "UCTl3QQTvqHFjurroKxexy2Q": "Olympic Games",
    "UCDRmGMSgrtZkOsh_NQl4_xw": "Secret Base",
    "UCddYvBABZ8J47nJxj-69RRw": "Athletic Interest",
    "UC3L9XPe0_FGfRG-CMGtBvFg": "JxmyHighroller",
    "UC5kS0l76kC0xOzMPtOmSFGw": "Chess.com",
    "UCoU7xxMfMAZmB7THNylLZ4g": "Carnegie Hall",
    "UCY1yTIi-DaxPbNtLCnwAM1g": "London Symphony Orchestra",
    "UCy_g32mFqxga8YMNhUKKl-Q": "Tolkien Untangled",
}
CHANNELS = {**LEARN, **CULTURE}
# Interviews and trailers name the actors and films most people read about, but Shorts fill these
# channels' newest uploads, so go four times further back.
DEEP = {
    "Vanity Fair",
    "First We Feast",
    "Oscars",
    "CRITERION",
    "Rotten Tomatoes Trailers",
    "Netflix",
    "HBO",
    "Warner Bros.",
    "Universal Pictures",
    "The Tonight Show Starring Jimmy Fallon",
    "The Graham Norton Show",
    "Team Coco",
    "Saturday Night Live",
}


class DailyUnits:
    """Units spent today, shared by every run on this machine. Google's day ends at midnight Pacific."""

    def __init__(self, cap: int, path: Path = STATE_DIR / "youtube-units.json",
                 today: Callable[[], str] = lambda: datetime.now(ZoneInfo("America/Los_Angeles")).date().isoformat()):
        self.cap, self.path, self._today = cap, path, today

    def used(self) -> int:
        if not self.path.exists():
            return 0
        data = json.loads(self.path.read_text())
        return data["used"] if data["day"] == self._today() else 0

    def check(self) -> None:
        if self.used() >= self.cap:
            raise Fatal(f"used today's {self.cap} units: progress is saved, re-run after midnight Pacific")

    def add(self, units: int) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps({"day": self._today(), "used": self.used() + units}))
        tmp.replace(self.path)


class YouTubeConnector(Connector):
    source = "youtube"
    rps = 5
    page_size = 50  # the most one request returns

    @classmethod
    def add_arguments(cls, parser: argparse.ArgumentParser) -> None:
        parser.add_argument("--per-channel", type=int, default=1000, help="newest uploads to look at per channel")
        parser.add_argument("--only", nargs="+", metavar="NAME", help="just these channels, from the start")
        parser.add_argument("--max-units", type=int, default=8000, help="stop after this many API units a day")

    def __init__(self, args: argparse.Namespace):
        super().__init__(args)
        self.units = DailyUnits(args.max_units)
        self.uploads: dict[str, str] = {}  # channel id → its uploads playlist
        self.channels = {i: n for i, n in CHANNELS.items() if not args.only or n in args.only}
        if unknown := set(args.only or ()) - set(self.channels.values()):
            raise Fatal(f"not in the channel list: {', '.join(sorted(unknown))}")

    def checkpoint_name(self) -> str | None:
        return None if self.args.only else self.source

    def depth(self, channel: str) -> int:
        return self.args.per_channel * (4 if self.channels[channel] in DEEP else 1)

    def headers(self) -> dict[str, str]:
        key = os.getenv("YOUTUBE_API_KEY")
        if not key:
            raise Fatal("set YOUTUBE_API_KEY in .env")
        # A header, not a query parameter, so the key never shows up in a logged URL.
        return {**super().headers(), "X-Goog-Api-Key": key}

    async def _get(self, path: str, **params: str | int) -> dict:
        """Every call used here costs one unit, and so does every retry of it."""
        self.units.check()
        before = self.http.metrics.requests
        try:
            return await self.http.get_json(f"{API}/{path}", params)
        finally:
            self.units.add(self.http.metrics.requests - before)

    async def open(self) -> None:
        ids = list(self.channels)
        for i in range(0, len(ids), 50):
            data = await self._get("channels", part="contentDetails", id=",".join(ids[i:i + 50]), maxResults=50)
            for c in data.get("items", []):
                self.uploads[c["id"]] = c["contentDetails"]["relatedPlaylists"]["uploads"]

    async def details(self, ids: list[str]) -> list[dict]:
        """Up to 50 videos. Deleted and private ones are left out."""
        data = await self._get("videos", part="snippet,contentDetails,status", id=",".join(ids), maxResults=50)
        return data.get("items", [])

    async def fetch_page(self, cursor: str | None, size: int) -> Page:
        """The cursor is "<channel>:<uploads done>:<YouTube's page token>"."""
        order = list(self.channels)
        channel, done_, token = cursor.split(":") if cursor else (order[0], "0", "")
        done = int(done_)
        later = order[order.index(channel) + 1:] if channel in order else []
        next_channel = f"{later[0]}:0:" if later else None
        if channel not in self.uploads:  # closed or renamed away
            return Page([], next_channel)
        try:
            listing = await self._get("playlistItems", part="contentDetails", playlistId=self.uploads[channel],
                                      maxResults=min(size, 50, self.depth(channel) - done),
                                      **({"pageToken": token} if token else {}))
        except httpx.HTTPStatusError as e:
            if e.response.status_code == 404:  # a channel with no uploads has no playlist either
                return Page([], next_channel)
            raise
        ids = [i["contentDetails"]["videoId"] for i in listing.get("items", [])]
        videos = []
        if ids:
            videos = await self.details(ids)
        done += len(ids)
        if (token := listing.get("nextPageToken")) and ids and done < self.depth(channel):
            return Page(videos, f"{channel}:{done}:{token}")
        return Page(videos, next_channel)

    def normalize(self, video: dict) -> ContentNode:
        snippet, details, status = video["snippet"], video.get("contentDetails") or {}, video.get("status") or {}
        title = plain_title(snippet.get("title"))
        seconds = duration_seconds(details.get("duration"))
        if not title:
            raise Skip("no title")
        if status.get("privacyStatus") != "public" or not status.get("embeddable"):
            raise Skip("can't be embedded")
        if snippet.get("liveBroadcastContent", "none") != "none":
            raise Skip("live or upcoming")
        if seconds < MIN_SECONDS or "#short" in title.lower():
            raise Skip("too short")
        if (details.get("contentRating") or {}).get("ytRating") == "ytAgeRestricted":
            raise Skip("age-restricted")
        if region_blocked(details.get("regionRestriction") or {}):
            raise Skip("blocked in the US or Canada")
        language = snippet.get("defaultAudioLanguage")
        if language and not language.lower().startswith(("en", "zxx")):  # zxx: no speech
            raise Skip("not in English")
        channel, published = snippet["channelTitle"], snippet["publishedAt"]
        thumbnails = snippet.get("thumbnails") or {}
        # These sizes are 16:9; the others have black bars.
        image = next((thumbnails[s]["url"] for s in ("maxres", "medium", "default") if s in thumbnails), None)
        return ContentNode(
            source="youtube",
            external_id=video["id"],
            kind="video",
            title=title,
            description=f"Video ({published[:4]}) by {channel}, {length(seconds)}",
            url=f"https://www.youtube.com/watch?v={video['id']}",
            media_url=image,
            license="CC BY" if status.get("license") == "creativeCommon" else "YouTube (embed only)",
            attribution=f"{channel} on YouTube",
            meta={
                "channel": channel,
                "channel_id": snippet["channelId"],
                "published_at": published,
                "seconds": seconds,
                "made_for_kids": bool(status.get("madeForKids")),
                # For the linker only: mostly links and sponsors, so cards don't show it.
                "video_description": shorten(snippet.get("description")) or None,
                "video_tags": (snippet.get("tags") or [])[:20],
            },
        )

    def describe(self, video: dict) -> str:
        snippet = video.get("snippet") or {}
        return f"{video.get('id')} {snippet.get('channelTitle') or ''}: {snippet.get('title') or ''}"[:80]


def plain_title(title: str | None) -> str | None:
    """YouTube titles are plain text already: "x < y" is not markup, so only tidy whitespace."""
    return " ".join(title.split()) or None if title else None


def duration_seconds(iso: str | None) -> int:
    """'PT1H2M3S' → 3723; 0 when missing (a live stream)."""
    m = re.fullmatch(r"P(?:(\d+)D)?(?:T(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?)?", iso or "")
    if not m:
        return 0
    days, hours, minutes, seconds = (int(x or 0) for x in m.groups())
    return ((days * 24 + hours) * 60 + minutes) * 60 + seconds


def length(seconds: int) -> str:
    """3723 → '1 h 2 min'."""
    minutes = max(1, round(seconds / 60))
    return f"{minutes // 60} h {minutes % 60} min" if minutes >= 60 else f"{minutes} min"


def region_blocked(restriction: dict) -> bool:
    if "allowed" in restriction:
        return not HOME_REGIONS <= set(restriction["allowed"])
    return bool(HOME_REGIONS & set(restriction.get("blocked") or []))
