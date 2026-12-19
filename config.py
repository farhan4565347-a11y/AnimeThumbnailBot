import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent


def _load_env_file(env_path: Path) -> None:
    if not env_path.exists():
        return
    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, val = line.split("=", 1)
        key = key.strip()
        val = val.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = val


_load_env_file(BASE_DIR / ".env")


class Config:
    BOT_TOKEN: str = os.getenv("BOT_TOKEN", "").strip()
    TMDB_API_KEY: str = os.getenv("TMDB_API_KEY", "").strip()
    DEFAULT_CHANNEL: str = os.getenv("DEFAULT_CHANNEL", "").strip()
    OWNER_ID: int = int(os.getenv("OWNER_ID", "0") or 0)
    PORT: int = int(os.getenv("PORT", "8080") or 8080)
    HOST: str = os.getenv("HOST", "0.0.0.0")
    DATA_DIR: Path = Path(os.getenv("DATA_DIR", str(BASE_DIR / "data")))
    ASSETS_DIR: Path = BASE_DIR / "assets"
    FONTS_DIR: Path = ASSETS_DIR / "fonts"
    OUTPUT_DIR: Path = BASE_DIR / "output"
    RENDER_EXTERNAL_URL: str = os.getenv("RENDER_EXTERNAL_URL", "").strip()

    @classmethod
    def ensure_dirs(cls) -> None:
        cls.DATA_DIR.mkdir(parents=True, exist_ok=True)
        cls.OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
