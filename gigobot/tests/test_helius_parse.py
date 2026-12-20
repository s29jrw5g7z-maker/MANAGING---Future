from gigobot.helius import parse_wallet_swap


def test_parse_partial_sell_percentage():
    wallet = "Wallet111111111111111111111111111111111"
    tx = {
        "meta": {
            "err": None,
            "preTokenBalances": [{"owner": wallet, "mint": "Tok", "uiTokenAmount": {"uiAmount": 100}}],
            "postTokenBalances": [{"owner": wallet, "mint": "Tok", "uiTokenAmount": {"uiAmount": 40}}],
        }
    }
    swap = parse_wallet_swap(tx, wallet)
    assert swap["side"] == "sell"
    assert abs(swap["pct"] - 60.0) < 0.01
