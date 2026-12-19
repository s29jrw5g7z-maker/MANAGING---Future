import os, tempfile, time, unittest
from unittest.mock import patch
import app
class Tests(unittest.TestCase):
 def test_valid_pair(self):
  p={'chainId':'solana','baseToken':{'address':'test'},'liquidity':{'usd':30000},'volume':{'h1':6000},'pairCreatedAt':(time.time()-1800)*1000}
  self.assertIsNone(app.check_pair(p));p['liquidity']['usd']=0;self.assertEqual(app.check_pair(p),'low_liquidity')
 def test_risk_fail_closed(self):
  self.assertEqual(app.check_risk({}),'missing_risk_data');r={'risks':[],'token':{'mintAuthority':None,'freezeAuthority':None}};self.assertIsNone(app.check_risk(r));r['token']['freezeAuthority']='danger';self.assertEqual(app.check_risk(r),'active_authority')
 def test_cost_accounting(self): self.assertEqual(app.pnl(10000000,10200000),100000)
 def test_quote_rejects_transaction(self):
  with patch.object(app,'api',return_value={'transaction':'signed','inputMint':'a','outputMint':'b','inAmount':'1','outAmount':'2'}),patch.object(app.time,'sleep'):
   with self.assertRaises(ValueError):app.quote('a','b',1)
 def test_fresh_db(self):
  with tempfile.TemporaryDirectory() as d,patch.object(app,'DB_PATH',d+'/test.sqlite'):
   self.assertEqual(app.summary()['closed'],0);self.assertEqual(app.summary()['mode'],'paper_only')
 def test_live_disabled(self):
  with patch.dict(os.environ,{'LIVE_TRADING':'true'}):
   with self.assertRaises(SystemExit):app.main()
if __name__=='__main__':unittest.main()
