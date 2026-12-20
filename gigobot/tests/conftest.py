import os
import sys
import tempfile

_tmp = tempfile.mkdtemp(prefix="gigo-test-")
os.environ.update({
    "GIGO_DATA_DIR": _tmp,
    "GIGO_DB_PATH": os.path.join(_tmp, "gigo.db"),
    "GIGO_MEMORY_JSON": os.path.join(_tmp, "trade_memory.json"),
    "TRADING_MODE": "paper",
    "GIGO_DASHBOARD_TOKEN": "",
    "GIGO_DASHBOARD_HOST": "127.0.0.1",
    "HELIUS_API_KEY": "",
    "SOLANA_PRIVATE_KEY": "",
    "GROQ_API_KEY": "",
    "GEMINI_API_KEY": "",
    "TELEGRAM_BOT_TOKEN": "",
    "SLACK_WEBHOOK_URL": "",
    "CALLOUT_AUTOPOST": "0",
    "WALLET_PAPER_HOURS": "48",
    "HOLDER_CONCENTRATION_GATE": "1",
})
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

import pytest
from solders.keypair import Keypair

from gigobot import db, memory
from gigobot.config import CONFIG


@pytest.fixture(autouse=True)
def fresh():
    CONFIG.reload()
    for path in (CONFIG.db_path, CONFIG.memory_json_path):
        if os.path.exists(path):
            os.remove(path)
    db.init_db()
    memory.init_memory()
    yield


@pytest.fixture
def pubkey():
    return str(Keypair().pubkey())


def good_facts(mint="Mint1111111111111111111111111111111111111"):
    return {
        "mint": mint,
        "symbol": "GOOD",
        "price": 0.001,
        "dev_funder": "11111111111111111111111111111111",
        "bundled_block0_pct": 5.0,
        "sniper_pct": 4.0,
        "top10_pct": 12.0,
        "first_hour_pct": 20.0,
        "mint_authority": None,
        "freeze_authority": None,
        "dev_pct": 2.0,
        "creator_holds": True,
    }
