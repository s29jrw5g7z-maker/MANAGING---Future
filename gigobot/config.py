"""GIGO BOT v2 settings, read from the environment. Secrets stay in env only."""
from __future__ import annotations

import os
from dataclasses import dataclass, field

from dotenv import load_dotenv

load_dotenv()

KNOWN_RUG_MINT = "QVjUFxgy8tNAiKyfEGZmFy2PPiMUpJWmCpjobMGpump"
PUMPFUN_PROGRAM = "6EF8rrecthR5Dkzon8Nwu78hRvfCKubJ14M5uBEwF6P"


def _bool(name: str, default: bool) -> bool:
    raw = os.getenv(name)
    if raw is None or raw == "":
        return default
    return raw.strip().lower() in ("1", "true", "yes", "on")


def _float(name: str, default: float) -> float:
    raw = os.getenv(name)
    return float(raw) if raw not in (None, "") else default


def _int(name: str, default: int) -> int:
    raw = os.getenv(name)
    return int(raw) if raw not in (None, "") else default


def _str(name: str, default: str = "") -> str:
    raw = os.getenv(name)
    return raw.strip() if raw not in (None, "") else default


def data_dir() -> str:
    return os.getenv("RAILWAY_VOLUME_MOUNT_PATH") or os.getenv("GIGO_DATA_DIR") or "data/gigo"


@dataclass
class Config:
    trading_mode: str = field(default_factory=lambda: _str("TRADING_MODE", "paper").lower())
    solana_rpc_url: str = field(
        default_factory=lambda: _str("SOLANA_RPC_URL", "https://api.mainnet-beta.solana.com")
    )
    helius_api_key: str = field(default_factory=lambda: _str("HELIUS_API_KEY"))
    helius_ws_url: str = field(default_factory=lambda: _str("HELIUS_WS_URL"))
    solana_private_key: str = field(default_factory=lambda: _str("SOLANA_PRIVATE_KEY"))
    jupiter_api_key: str = field(default_factory=lambda: _str("JUPITER_API_KEY"))
    telegram_bot_token: str = field(default_factory=lambda: _str("TELEGRAM_BOT_TOKEN"))
    telegram_chat_id: str = field(default_factory=lambda: _str("TELEGRAM_CHAT_ID"))
    slack_webhook_url: str = field(default_factory=lambda: _str("SLACK_WEBHOOK_URL"))
    groq_api_key: str = field(default_factory=lambda: _str("GROQ_API_KEY"))
    gemini_api_key: str = field(default_factory=lambda: _str("GEMINI_API_KEY"))
    anthropic_api_key: str = field(default_factory=lambda: _str("ANTHROPIC_API_KEY"))
    gmgn_api_key: str = field(default_factory=lambda: _str("GMGN_API_KEY"))
    gmgn_enabled: bool = field(default_factory=lambda: _bool("GMGN_ENABLED", False))
    rugcheck_api_key: str = field(default_factory=lambda: _str("RUGCHECK_API_KEY"))

    stop_loss_pct: float = field(default_factory=lambda: _float("GIGO_STOP_LOSS_PCT", -25.0))
    trail_activate_pct: float = field(default_factory=lambda: _float("GIGO_TRAIL_ACTIVATE_PCT", 30.0))
    trail_drop_pct: float = field(default_factory=lambda: _float("GIGO_TRAIL_DROP_PCT", 12.0))
    wallet_paper_hours: float = field(default_factory=lambda: _float("WALLET_PAPER_HOURS", 48.0))
    mirror_size_sol: float = field(default_factory=lambda: _float("MIRROR_SIZE_SOL", 0.05))
    velocity_size_sol: float = field(default_factory=lambda: _float("VELOCITY_SIZE_SOL", 0.05))

    velocity_min_age_s: int = field(default_factory=lambda: _int("VELOCITY_MIN_AGE_S", 180))
    velocity_max_age_s: int = field(default_factory=lambda: _int("VELOCITY_MAX_AGE_S", 600))
    velocity_min_buyers: int = field(default_factory=lambda: _int("VELOCITY_MIN_BUYERS", 15))
    velocity_min_buy_sell_ratio: float = field(
        default_factory=lambda: _float("VELOCITY_MIN_BUY_SELL_RATIO", 3.0)
    )
    velocity_curve_min: float = field(default_factory=lambda: _float("VELOCITY_CURVE_MIN", 25.0))
    velocity_curve_max: float = field(default_factory=lambda: _float("VELOCITY_CURVE_MAX", 65.0))
    velocity_mcap_min: float = field(default_factory=lambda: _float("VELOCITY_MCAP_MIN", 12_000.0))
    velocity_mcap_max: float = field(default_factory=lambda: _float("VELOCITY_MCAP_MAX", 35_000.0))
    velocity_max_dev_pct: float = field(default_factory=lambda: _float("VELOCITY_MAX_DEV_PCT", 5.0))

    max_bundled_block0_pct: float = field(default_factory=lambda: _float("MAX_BUNDLED_BLOCK0_PCT", 20.0))
    max_sniper_pct: float = field(default_factory=lambda: _float("MAX_SNIPER_PCT", 25.0))
    max_top10_holder_pct: float = field(default_factory=lambda: _float("GIGO_MAX_TOP10_HOLDER_PCT", 25.0))
    max_first_hour_pump_pct: float = field(default_factory=lambda: _float("MAX_FIRST_HOUR_PUMP_PCT", 140.0))
    holder_concentration_gate: bool = field(
        default_factory=lambda: _bool("HOLDER_CONCENTRATION_GATE", True)
    )

    memory_skip_score: int = field(default_factory=lambda: _int("MEMORY_SKIP_SCORE", 80))
    memory_watch_score: int = field(default_factory=lambda: _int("MEMORY_WATCH_SCORE", 60))
    memory_watch_recheck_s: int = field(default_factory=lambda: _int("MEMORY_WATCH_RECHECK_S", 600))
    reentry_cooldown_s: int = field(default_factory=lambda: _int("REENTRY_COOLDOWN_S", 1800))
    loss_streak_pause: int = field(default_factory=lambda: _int("LOSS_STREAK_PAUSE", 3))
    loss_streak_pause_s: int = field(default_factory=lambda: _int("LOSS_STREAK_PAUSE_S", 1800))

    callout_autopost: bool = field(default_factory=lambda: _bool("CALLOUT_AUTOPOST", False))
    callout_min_gain_pct: float = field(default_factory=lambda: _float("CALLOUT_MIN_GAIN_PCT", 20.0))
    callout_window_s: int = field(default_factory=lambda: _int("CALLOUT_WINDOW_S", 900))
    callout_cooldown_s: int = field(default_factory=lambda: _int("CALLOUT_COOLDOWN_S", 5400))
    callout_max_per_day: int = field(default_factory=lambda: _int("CALLOUT_MAX_PER_DAY", 4))
    callout_account: str = field(default_factory=lambda: _str("CALLOUT_ACCOUNT", "@ShyVibeLeader"))
    callout_lang: str = field(default_factory=lambda: _str("CALLOUT_LANG", "nl"))
    pump_session_path: str = field(default_factory=lambda: _str("PUMP_SESSION_PATH", "pump_session.json"))

    dashboard_host: str = field(default_factory=lambda: _str("GIGO_DASHBOARD_HOST", _str("DASHBOARD_HOST", "127.0.0.1")))
    dashboard_port: int = field(
        default_factory=lambda: _int("PORT", _int("GIGO_DASHBOARD_PORT", 8789))
    )
    dashboard_token: str = field(default_factory=lambda: _str("GIGO_DASHBOARD_TOKEN", _str("DASHBOARD_TOKEN")))
    db_path: str = field(default_factory=lambda: _str("GIGO_DB_PATH") or os.path.join(data_dir(), "gigo.db"))
    memory_json_path: str = field(
        default_factory=lambda: _str("GIGO_MEMORY_JSON") or os.path.join(data_dir(), "trade_memory.json")
    )
    poll_seconds: float = field(default_factory=lambda: _float("GIGO_POLL_SECONDS", 8.0))

    def reload(self) -> None:
        fresh = Config()
        self.__dict__.update(fresh.__dict__)

    @property
    def live_globally(self) -> bool:
        return self.trading_mode == "live"

    def helius_http_url(self) -> str:
        if self.helius_api_key:
            return f"https://mainnet.helius-rpc.com/?api-key={self.helius_api_key}"
        return self.solana_rpc_url

    def helius_websocket_url(self) -> str:
        if self.helius_ws_url:
            return self.helius_ws_url
        if self.helius_api_key:
            return f"wss://mainnet.helius-rpc.com/?api-key={self.helius_api_key}"
        return ""


CONFIG = Config()
