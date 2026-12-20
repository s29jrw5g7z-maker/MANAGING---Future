from gigobot.helius import parse_pump_create, parse_wallet_swap

WALLET = "Wallet111111111111111111111111111111111"


def _tx(pre_amt, post_amt, pre_sol, post_sol, mint="Tok", ui=True):
    def amount(value):
        if ui:
            return {"uiAmount": value, "amount": str(int(value * 1_000_000)), "decimals": 6}
        return {"uiAmount": None, "amount": str(int(value * 1_000_000)), "decimals": 6}

    return {
        "transaction": {"message": {"accountKeys": [WALLET]}},
        "meta": {
            "err": None,
            "preBalances": [pre_sol],
            "postBalances": [post_sol],
            "preTokenBalances": [{"owner": WALLET, "mint": mint, "uiTokenAmount": amount(pre_amt)}],
            "postTokenBalances": [{"owner": WALLET, "mint": mint, "uiTokenAmount": amount(post_amt)}],
        },
    }


def test_parse_partial_sell_percentage():
    swap = parse_wallet_swap(_tx(100, 40, 1_000_000_000, 1_200_000_000), WALLET)
    assert swap["side"] == "sell"
    assert abs(swap["pct"] - 60.0) < 0.01


def test_null_ui_amount_uses_raw_amount():
    swap = parse_wallet_swap(_tx(100, 40, 1_000_000_000, 1_200_000_000, ui=False), WALLET)
    assert swap["side"] == "sell"
    assert abs(swap["pct"] - 60.0) < 0.01


def test_transfer_without_sol_move_is_not_a_swap():
    assert parse_wallet_swap(_tx(100, 40, 1_000_000_000, 1_000_000_000), WALLET) is None


def test_wsol_is_not_the_traded_mint():
    tx = _tx(1, 2, 2_000_000_000, 1_000_000_000, mint="So11111111111111111111111111111111111111112")
    assert parse_wallet_swap(tx, WALLET) is None


def test_buy_needs_sol_out():
    swap = parse_wallet_swap(_tx(0, 50, 2_000_000_000, 1_500_000_000), WALLET)
    assert swap["side"] == "buy"
    assert swap["mint"] == "Tok"


def test_launch_parser_requires_create_log_and_block_time():
    ordinary = {
        "blockTime": 100,
        "meta": {
            "logMessages": ["Program log: Instruction: Buy"],
            "postTokenBalances": [{"mint": "AbcPump"}],
        },
    }
    assert parse_pump_create(ordinary) is None
    created = {
        "blockTime": 123,
        "meta": {
            "logMessages": ["Program log: Instruction: Create"],
            "postTokenBalances": [{"mint": "Abcdefpump"}],
        },
    }
    launch = parse_pump_create(created)
    assert launch["mint"] == "Abcdefpump"
    assert launch["launch_ts"] == 123.0
    created["blockTime"] = None
    assert parse_pump_create(created) is None
