import html
import re
from typing import Any, Dict, List, Optional

import aiohttp

ANILIST_ENDPOINT = "https://graphql.anilist.co"

_SEARCH_QUERY = """
query ($search: String, $perPage: Int) {
  Page(page: 1, perPage: $perPage) {
    media(search: $search, type: ANIME, sort: [SEARCH_MATCH, POPULARITY_DESC]) {
      id
      idMal
      title {
        romaji
        english
        native
      }
      format
      status
      episodes
      duration
      season
      seasonYear
      startDate {
        year
        month
        day
      }
      averageScore
      meanScore
      genres
      synonyms
      description(asHtml: false)
      source
      isAdult
      countryOfOrigin
      studios(isMain: true) {
        nodes {
          name
        }
      }
      coverImage {
        extraLarge
        large
        color
      }
      bannerImage
      siteUrl
    }
  }
}
"""

_GET_BY_ID_QUERY = """
query ($id: Int) {
  Media(id: $id, type: ANIME) {
    id
    idMal
    title {
      romaji
      english
      native
    }
    format
    status
    episodes
    duration
    season
    seasonYear
    startDate {
      year
      month
      day
    }
    averageScore
    meanScore
    genres
    synonyms
    description(asHtml: false)
    source
    isAdult
    countryOfOrigin
    studios(isMain: true) {
      nodes {
        name
      }
    }
    coverImage {
      extraLarge
      large
      color
    }
    bannerImage
    siteUrl
    relations {
      edges {
        relationType
        node {
          id
          type
          format
          title {
            romaji
            english
          }
        }
      }
    }
  }
}
"""

_TAG_RE = re.compile(r"<[^>]+>")


def clean_description(raw: Optional[str]) -> str:
    if not raw:
        return "No synopsis available."
    text = html.unescape(raw)
    text = text.replace("<br>", " ").replace("<br/>", " ").replace("<br />", " ")
    text = _TAG_RE.sub("", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text or "No synopsis available."


def normalize_anilist_media(media: Dict[str, Any]) -> Dict[str, Any]:
    title_obj = media.get("title") or {}
    english = title_obj.get("english")
    romaji = title_obj.get("romaji")
    native = title_obj.get("native")
    display_title = english or romaji or native or "Unknown Anime"

    year = media.get("seasonYear") or (media.get("startDate") or {}).get("year")
    studios = [n.get("name") for n in (media.get("studios") or {}).get("nodes", []) if n.get("name")]

    raw_status = (media.get("status") or "UNKNOWN").upper()
    status_map = {
        "FINISHED": "COMPLETED",
        "RELEASING": "AIRING",
        "NOT_YET_RELEASED": "UPCOMING",
        "CANCELLED": "CANCELLED",
        "HIATUS": "HIATUS",
    }
    status_label = status_map.get(raw_status, raw_status.replace("_", " "))

    raw_score = media.get("averageScore") or media.get("meanScore")
    score_10 = round(raw_score / 10.0, 1) if raw_score else None

    origin = (media.get("countryOfOrigin") or "JP").upper()
    lang_map = {"JP": "Japanese", "CN": "Chinese", "KR": "Korean", "US": "English"}

    return {
        "anilist_id": media.get("id"),
        "mal_id": media.get("idMal"),
        "title": display_title,
        "title_english": english or "",
        "title_romaji": romaji or "",
        "title_native": native or "",
        "format": (media.get("format") or "TV").upper(),
        "status": status_label,
        "episodes": media.get("episodes"),
        "duration": media.get("duration"),
        "year": year,
        "season_name": media.get("season") or "",
        "score_10": score_10,
        "score_100": raw_score,
        "genres": media.get("genres") or [],
        "synonyms": media.get("synonyms") or [],
        "description": clean_description(media.get("description")),
        "source": (media.get("source") or "ORIGINAL").replace("_", " ").title(),
        "studios": studios,
        "studio": studios[0] if studios else "Unknown Studio",
        "is_adult": bool(media.get("isAdult")),
        "language": lang_map.get(origin, "Japanese"),
        "poster_url": (media.get("coverImage") or {}).get("extraLarge")
        or (media.get("coverImage") or {}).get("large"),
        "banner_url": media.get("bannerImage"),
        "accent_hint": (media.get("coverImage") or {}).get("color"),
        "site_url": media.get("siteUrl") or f"https://anilist.co/anime/{media.get('id')}",
    }


class AniListClient:
    """Async GraphQL client for AniList."""

    def __init__(self, session: Optional[aiohttp.ClientSession] = None) -> None:
        self._external_session = session

    async def _post(self, query: str, variables: Dict[str, Any]) -> Dict[str, Any]:
        close_after = False
        session = self._external_session
        if session is None or session.closed:
            session = aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=15))
            close_after = True

        try:
            async with session.post(
                ANILIST_ENDPOINT,
                json={"query": query, "variables": variables},
                headers={"Content-Type": "application/json", "Accept": "application/json"},
            ) as resp:
                resp.raise_for_status()
                return await resp.json()
        finally:
            if close_after:
                await session.close()

    async def search_anime(self, query: str, limit: int = 8) -> List[Dict[str, Any]]:
        data = await self._post(_SEARCH_QUERY, {"search": query, "perPage": limit})
        media_list = ((data.get("data") or {}).get("Page") or {}).get("media") or []
        return [normalize_anilist_media(m) for m in media_list]

    async def get_anime(self, anilist_id: int) -> Optional[Dict[str, Any]]:
        data = await self._post(_GET_BY_ID_QUERY, {"id": anilist_id})
        media = (data.get("data") or {}).get("Media")
        if not media:
            return None
        return normalize_anilist_media(media)
