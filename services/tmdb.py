import re
from difflib import SequenceMatcher
from typing import Any, Dict, List, Optional, Tuple

import aiohttp

from config import Config

TMDB_API_BASE = "https://api.themoviedb.org/3"
TMDB_IMG_ORIGINAL = "https://image.tmdb.org/t/p/original"
TMDB_IMG_W780 = "https://image.tmdb.org/t/p/w780"
TMDB_IMG_W1280 = "https://image.tmdb.org/t/p/w1280"

_LANG_NAMES = {
    "ja": "Japanese",
    "en": "English",
    "ko": "Korean",
    "zh": "Chinese",
    "hi": "Hindi",
    "es": "Spanish",
    "fr": "French",
    "de": "German",
}

_SEASON_SUFFIX_RE = re.compile(
    r"\s*(?::|-)?\s*(?:season\s*\d+|part\s*\d+|\d+(?:st|nd|rd|th)\s*season|cour\s*\d+)\s*$",
    re.IGNORECASE,
)


def _clean_title_for_tmdb(title: str) -> str:
    return _SEASON_SUFFIX_RE.sub("", title or "").strip()


def _extract_season_number(title: str) -> Optional[int]:
    m = re.search(r"(?:season\s*(\d+)|(\d+)(?:st|nd|rd|th)\s*season)", title or "", re.IGNORECASE)
    if m:
        return int(m.group(1) or m.group(2))
    return None


def _similarity(a: str, b: str) -> float:
    return SequenceMatcher(None, (a or "").lower().strip(), (b or "").lower().strip()).ratio()


class TMDBClient:
    """Async TMDB v3 client for official logos, backdrops, ratings, and content ratings."""

    def __init__(self, api_key: Optional[str] = None, session: Optional[aiohttp.ClientSession] = None) -> None:
        self.api_key = (api_key or Config.TMDB_API_KEY).strip()
        self._external_session = session

    async def _get(self, path: str, params: Optional[Dict[str, Any]] = None) -> Optional[Dict[str, Any]]:
        if not self.api_key:
            return None
        query = dict(params or {})
        query["api_key"] = self.api_key

        close_after = False
        session = self._external_session
        if session is None or session.closed:
            session = aiohttp.ClientSession(
                timeout=aiohttp.ClientTimeout(total=8, connect=4),
                connector=aiohttp.TCPConnector(ssl=True),
            )
            close_after = True

        try:
            async with session.get(f"{TMDB_API_BASE}{path}", params=query) as resp:
                if resp.status != 200:
                    return None
                return await resp.json()
        except TimeoutError:
            raise
        except Exception:
            return None
        finally:
            if close_after:
                await session.close()

    async def _search(self, media_type: str, query: str) -> List[Dict[str, Any]]:
        if not query:
            return []
        data = await self._get(f"/search/{media_type}", {"query": query, "include_adult": "false"})
        return (data or {}).get("results") or []

    def _score_candidate(
        self,
        item: Dict[str, Any],
        target_titles: List[str],
        target_year: Optional[int],
    ) -> float:
        name = item.get("name") or item.get("title") or ""
        orig = item.get("original_name") or item.get("original_title") or ""
        best_sim = max(
            max(_similarity(name, t), _similarity(orig, t))
            for t in target_titles if t
        )
        score = best_sim * 100.0

        # Strongly prefer Animation (genre 16) and Japanese origin for anime.
        genre_ids = item.get("genre_ids") or []
        if 16 in genre_ids:
            score += 25.0
        if item.get("original_language") == "ja":
            score += 15.0

        date_str = item.get("first_air_date") or item.get("release_date") or ""
        if target_year and len(date_str) >= 4 and date_str[:4].isdigit():
            diff = abs(int(date_str[:4]) - int(target_year))
            if diff == 0:
                score += 20.0
            elif diff <= 2:
                score += 10.0
            elif diff > 8:
                score -= 10.0

        score += min(float(item.get("popularity") or 0) * 0.05, 10.0)
        return score

    @staticmethod
    def _pick_best_logo(logos: List[Dict[str, Any]]) -> Optional[str]:
        png_logos = [
            lg for lg in logos
            if (lg.get("file_path") or "").lower().endswith(".png")
        ]
        if not png_logos:
            return None

        def _logo_rank(lg: Dict[str, Any]) -> Tuple[int, float, int]:
            lang = lg.get("iso_639_1")
            lang_score = 3 if lang == "en" else (2 if lang is None else (1 if lang == "ja" else 0))
            vote = float(lg.get("vote_average") or 0.0)
            width = int(lg.get("width") or 0)
            return (lang_score, vote, width)

        best = max(png_logos, key=_logo_rank)
        return f"{TMDB_IMG_ORIGINAL}{best['file_path']}"

    @staticmethod
    def _pick_content_rating(details: Dict[str, Any], media_type: str, is_adult: bool) -> str:
        if is_adult:
            return "TV-MA"
        if media_type == "tv":
            results = ((details.get("content_ratings") or {}).get("results")) or []
            by_country = {r.get("iso_3166_1"): r.get("rating") for r in results if r.get("rating")}
            for country in ("US", "GB", "JP", "IN"):
                if country in by_country:
                    return by_country[country]
            if results and results[0].get("rating"):
                return results[0]["rating"]
            return "TV-14"
        else:
            results = ((details.get("release_dates") or {}).get("results")) or []
            for country in ("US", "GB", "JP", "IN"):
                for r in results:
                    if r.get("iso_3166_1") == country:
                        for rd in r.get("release_dates") or []:
                            cert = (rd.get("certification") or "").strip()
                            if cert:
                                return cert
            return "PG-13"

    async def match_anime(self, anime: Dict[str, Any]) -> Dict[str, Any]:
        """Match an AniList anime record with TMDB and return enriched assets & metadata."""
        if not self.api_key:
            return {}

        is_movie = anime.get("format") == "MOVIE"
        media_type = "movie" if is_movie else "tv"

        raw_titles = [
            anime.get("title_english") or "",
            anime.get("title_romaji") or "",
            anime.get("title") or "",
        ]
        # Build deduplicated query candidates (both exact and cleaned without Season suffix).
        queries: List[str] = []
        for t in raw_titles + [t for t in (anime.get("synonyms") or [])[:2]]:
            for variant in (t.strip(), _clean_title_for_tmdb(t)):
                if variant and variant not in queries:
                    queries.append(variant)

        candidates: Dict[int, Dict[str, Any]] = {}
        try:
            for q in queries[:4]:
                results = await self._search(media_type, q)
                for item in results[:6]:
                    if item.get("id"):
                        candidates[item["id"]] = item
                if candidates and len(queries) > 1:
                    if any(16 in (c.get("genre_ids") or []) for c in candidates.values()):
                        break

            # Fallback cross-type search if nothing found.
            if not candidates:
                alt_type = "tv" if media_type == "movie" else "movie"
                for q in queries[:2]:
                    results = await self._search(alt_type, q)
                    for item in results[:5]:
                        if item.get("id"):
                            candidates[item["id"]] = item
                if candidates:
                    media_type = alt_type

            if not candidates:
                return {}

            target_titles = [t for t in queries if t]
            best_item = max(
                candidates.values(),
                key=lambda item: self._score_candidate(item, target_titles, anime.get("year")),
            )
            best_score = self._score_candidate(best_item, target_titles, anime.get("year"))
            if best_score < 45.0:
                return {}

            tmdb_id = best_item["id"]
            append = "images,content_ratings" if media_type == "tv" else "images,release_dates"
            details = await self._get(
                f"/{media_type}/{tmdb_id}",
                {
                    "append_to_response": append,
                    "include_image_language": "en,ja,null",
                },
            )
        except TimeoutError:
            return {}
        if not details:
            return {}

        images = details.get("images") or {}
        logos = images.get("logos") or []
        logo_url = self._pick_best_logo(logos)

        backdrop_path = details.get("backdrop_path")
        if not backdrop_path and images.get("backdrops"):
            backdrop_path = images["backdrops"][0].get("file_path")

        poster_path = details.get("poster_path")
        if not poster_path and images.get("posters"):
            poster_path = images["posters"][0].get("file_path")

        runtime = None
        if media_type == "tv":
            rt_list = details.get("episode_run_time") or []
            if rt_list:
                runtime = rt_list[0]
            elif (details.get("last_episode_to_air") or {}).get("runtime"):
                runtime = details["last_episode_to_air"]["runtime"]
        else:
            runtime = details.get("runtime")

        vote_avg = details.get("vote_average")
        tmdb_rating = round(float(vote_avg), 1) if vote_avg and float(vote_avg) > 0 else None

        orig_lang_code = details.get("original_language") or "ja"
        language = _LANG_NAMES.get(orig_lang_code, orig_lang_code.upper())

        season_num = _extract_season_number(anime.get("title_english") or anime.get("title_romaji") or "")
        if not season_num and media_type == "tv":
            season_num = 1 if (details.get("number_of_seasons") or 1) >= 1 else None

        return {
            "tmdb_id": tmdb_id,
            "tmdb_type": media_type,
            "tmdb_url": f"https://www.themoviedb.org/{media_type}/{tmdb_id}",
            "logo_url": logo_url,
            "backdrop_url": f"{TMDB_IMG_W1280}{backdrop_path}" if backdrop_path else None,
            "tmdb_poster_url": f"{TMDB_IMG_W780}{poster_path}" if poster_path else None,
            "tmdb_rating": tmdb_rating,
            "runtime": runtime,
            "language": language,
            "rated": self._pick_content_rating(details, media_type, bool(anime.get("is_adult"))),
            "seasons_count": details.get("number_of_seasons"),
            "season_number": season_num,
            "tagline": (details.get("tagline") or "").strip(),
        }
