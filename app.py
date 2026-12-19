"""MemeCoin Hunter/Sniper V1 — isolated, read-only quote-based paper experiment.
No signing code, wallets, or transaction-submission endpoint exists in this build.
"""
import json, os, time, threading, sqlite3, logging, urllib.request, urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
SOL = 'So11111111111111111111111111111111111111112'
LAMPORTS = 1_000_000_000
PAPER_NOTIONAL = 10_000_000  # arbitrary simulated 0.01 SOL, not a live recommendation
MAX_POSITIONS = 2
SIM_FEE = 100_000  # explicit hypothetical per round trip network overhead, not a guaranteed fee
MAX_ROUND_TRIP = .05
POLL = max(90, int(os.getenv('POLL_SECONDS', '120')))
DB_PATH = os.getenv('PAPER_DB_PATH', 'paper.sqlite3')
LOCK = threading.RLock()
LOG = logging.getLogger('hunter')


def api(url, headers=None):
    start = time.monotonic()
    req = urllib.request.Request(url, headers={'Accept':'application/json','User-Agent':'MemeCoinHunterPaper/1.0', **(headers or {})})
    with urllib.request.urlopen(req, timeout=12) as res:
        data = json.load(res)
    LOG.info('GET %s %dms', urllib.parse.urlsplit(url).hostname, int((time.monotonic()-start)*1000))
    return data


def quote(inp, out, amount):
    key = os.getenv('JUPITER_API_KEY')
    time.sleep(1.1 if key else 2.2)
    args = urllib.parse.urlencode({'inputMint':inp,'outputMint':out,'amount':str(amount)})
    q = api('https://api.jup.ag/swap/v2/order?'+args, {'x-api-key':key} if key else {})
    if q.get('errorCode') or q.get('transaction') or q.get('inputMint') != inp or q.get('outputMint') != out:
        raise ValueError('invalid quote')
    if int(q.get('inAmount',0)) != amount or int(q.get('outAmount',0)) <= 0:
        raise ValueError('invalid quote amount')
    return int(q['outAmount'])


def connect():
    conn = sqlite3.connect(DB_PATH, timeout=10)
    conn.row_factory = sqlite3.Row
    conn.executescript('''CREATE TABLE IF NOT EXISTS positions(mint TEXT PRIMARY KEY, opened REAL, tokens INTEGER, cost INTEGER, entry_exit INTEGER, closed REAL, proceeds INTEGER, reason TEXT); CREATE TABLE IF NOT EXISTS events(ts REAL, kind TEXT, mint TEXT, reason TEXT);''')
    return conn


def event(conn, kind, mint, reason):
    conn.execute('INSERT INTO events VALUES(?,?,?,?)',(time.time(),kind,mint,reason[:180])); conn.commit()
    LOG.info('%s %s %s',kind,mint[:10],reason[:180])


def check_pair(p):
    # Heuristic gates for the experiment, not evidence of safety or market profitability.
    if p.get('chainId') != 'solana' or not isinstance(p.get('baseToken'),dict): return 'wrong_chain'
    liq=float((p.get('liquidity') or {}).get('usd') or 0)
    vol=float((p.get('volume') or {}).get('h1') or 0)
    age=time.time()-float(p.get('pairCreatedAt') or 0)/1000
    if liq < 25000: return 'low_liquidity'
    if vol < 5000: return 'low_volume'
    if not 900 <= age <= 86400: return 'outside_age_window'
    return None


def check_risk(r):
    if not isinstance(r,dict) or not isinstance(r.get('risks'),list): return 'missing_risk_data'
    if not r.get('token') or not isinstance(r['token'],dict): return 'missing_token_data'
    t=r['token']
    if 'mintAuthority' not in t or 'freezeAuthority' not in t: return 'missing_authority_data'
    if t['mintAuthority'] or t['freezeAuthority']: return 'active_authority'
    if r.get('rugged'): return 'rugged'
    if any(str(x.get('level','')).lower() in ('danger','warn','warning') for x in r['risks'] if isinstance(x,dict)): return 'risk_flag'
    return None


def pnl(cost, tokens_back): return tokens_back - cost - SIM_FEE


def scan():
    with LOCK, connect() as db:
        # Unobservable exits remain open; no invented sell fills.
        for p in db.execute('SELECT * FROM positions WHERE closed IS NULL').fetchall():
            try:
                value=quote(p['mint'], SOL, p['tokens'])
                change=pnl(p['cost'],value)/p['cost']
                if time.time()-p['opened'] >= 900 or change <= -.10 or change >= .15:
                    db.execute('UPDATE positions SET closed=?,proceeds=?,reason=? WHERE mint=?',(time.time(),value,'paper_quote_exit',p['mint']));db.commit()
                    event(db,'exit',p['mint'],f'simulated pnl lamports={pnl(p["cost"],value)}')
            except Exception as e: event(db,'exit_unpriced',p['mint'],type(e).__name__)
        seen=set(); pools=api('https://api.geckoterminal.com/api/v2/networks/solana/new_pools').get('data',[])
        for row in pools[:5]:
            mint=((row.get('relationships') or {}).get('base_token') or {}).get('data',{}).get('id','').removeprefix('solana_')
            if not mint or mint==SOL or mint in seen: continue
            seen.add(mint)
            if db.execute('SELECT 1 FROM positions WHERE mint=?',(mint,)).fetchone(): continue
            try:
                pairs=api('https://api.dexscreener.com/token-pairs/v1/solana/'+urllib.parse.quote(mint,safe=''))
                matches=[p for p in pairs if (p.get('baseToken') or {}).get('address')==mint]
                if not matches: event(db,'reject',mint,'no_pair'); continue
                pair=max(matches,key=lambda p:float((p.get('liquidity') or {}).get('usd') or 0))
                reason=check_pair(pair)
                if reason: event(db,'reject',mint,reason);continue
                risk=api('https://api.rugcheck.xyz/v1/tokens/'+urllib.parse.quote(mint,safe='')+'/report')
                reason=check_risk(risk)
                if reason: event(db,'reject',mint,reason);continue
                if db.execute('SELECT COUNT(*) FROM positions WHERE closed IS NULL').fetchone()[0]>=MAX_POSITIONS: event(db,'reject',mint,'capacity');continue
                qty=quote(SOL,mint,PAPER_NOTIONAL);back=quote(mint,SOL,qty)
                if -pnl(PAPER_NOTIONAL,back)/PAPER_NOTIONAL>MAX_ROUND_TRIP: event(db,'reject',mint,'quote_round_trip_cost');continue
                db.execute('INSERT INTO positions(mint,opened,tokens,cost,entry_exit) VALUES(?,?,?,?,?)',(mint,time.time(),qty,PAPER_NOTIONAL,back));db.commit()
                event(db,'entry',mint,'hypothetical quote fill; no order sent')
            except Exception as e: event(db,'error',mint,type(e).__name__)


def summary():
    with LOCK, connect() as db:
        closed=db.execute('SELECT cost,proceeds FROM positions WHERE closed IS NOT NULL').fetchall()
        counts={r['kind']:r['n'] for r in db.execute('SELECT kind, COUNT(*) n FROM events GROUP BY kind')}
        return {'mode':'paper_only','positions_open':db.execute('SELECT COUNT(*) FROM positions WHERE closed IS NULL').fetchone()[0], 'closed':len(closed),'realized_sim_pnl_sol':sum(pnl(r['cost'],r['proceeds']) for r in closed)/LAMPORTS,'events':counts,'simulated_fee_lamports':SIM_FEE,'note':'Quotes are hypothetical, not execution; open positions excluded from realized P&L.'}


def worker():
    while True:
        try: scan(); LOG.info('PAPER_RESULT %s',json.dumps(summary()))
        except Exception as e: LOG.error('scan failed: %s',type(e).__name__)
        time.sleep(POLL)


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path=='/healthz': data={'ok':True,'mode':'paper_only'}
        elif self.path=='/': data=summary()
        else: self.send_error(404);return
        body=json.dumps(data).encode(); self.send_response(200);self.send_header('Content-Type','application/json');self.send_header('Content-Length',str(len(body)));self.end_headers();self.wfile.write(body)


def main():
    if os.getenv('LIVE_TRADING','false').lower() not in ('false','0','no',''): raise SystemExit('Live trading disabled in this build')
    logging.basicConfig(level=logging.INFO,format='%(asctime)s %(levelname)s %(message)s')
    with connect(): pass
    if '--once' in __import__('sys').argv: scan();print(json.dumps(summary(),indent=2));return
    threading.Thread(target=worker,daemon=True).start()
    ThreadingHTTPServer(('0.0.0.0',int(os.getenv('PORT','8080'))),Handler).serve_forever()

if __name__=='__main__': main()
