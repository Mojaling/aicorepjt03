import unittest
from datetime import datetime, timedelta, timezone

from scripts.evaluate_weekly_movers import COHORT, eligibility, market_evidence


NOW=datetime(2026,11,19,8,tzinfo=timezone.utc)
TOKEN="0x"+"a"*40


def quote(**changes):
    return {"market_cap":1000000,"price_change_percentage_7d_in_currency":100,"last_updated":NOW.isoformat(),**changes}


class CohortRulesTests(unittest.TestCase):
    def test_exact_cap_and_return_boundaries_and_mixed_group_directions(self):
        self.assertEqual(eligibility(quote(),TOKEN,"상승군",NOW),[])
        self.assertEqual(eligibility(quote(price_change_percentage_7d_in_currency=-50),TOKEN,"하락군",NOW),[])
        self.assertTrue(eligibility(quote(price_change_percentage_7d_in_currency=99.99),TOKEN,"상승군",NOW))
        self.assertTrue(eligibility(quote(price_change_percentage_7d_in_currency=-49.99),TOKEN,"하락군",NOW))
        self.assertTrue(eligibility(quote(market_cap=999999),TOKEN,"상승군",NOW))

    def test_fdv_is_never_substituted_for_circulating_market_cap(self):
        self.assertTrue(eligibility(quote(market_cap=None,fully_diluted_valuation=1000000000),TOKEN,"상승군",NOW))
        for value in (None,True,"NaN","Infinity"):
            self.assertTrue(eligibility(quote(price_change_percentage_7d_in_currency=value),TOKEN,"상승군",NOW))

    def test_old_prices_future_prices_and_wrong_chain_addresses_are_rejected(self):
        for at in (NOW-timedelta(days=2),NOW+timedelta(hours=1)):
            self.assertTrue(eligibility(quote(last_updated=at.isoformat()),TOKEN,"상승군",NOW))
        self.assertTrue(eligibility(quote(last_updated=None),TOKEN,"상승군",NOW))
        for address in (None,"invalid","0x123"):
            self.assertTrue(eligibility(quote(),address,"상승군",NOW))

    def test_weex_requires_matching_live_spot_pair_and_enabled_trading(self):
        spec=COHORT[0]
        row={"symbol":"CZRUSDT","baseAsset":"CZR","quoteAsset":"USDT","status":"TRADING","enableTrade":True}
        self.assertTrue(market_evidence(spec,{"symbols":[row]})["confirmed"])
        for changes in ({"status":"BREAK"},{"enableTrade":False},{"symbol":"CZRUSDC"},{"baseAsset":"OTHER"}):
            self.assertFalse(market_evidence(spec,{"symbols":[{**row,**changes}]})["confirmed"])

    def test_mexc_and_gate_require_asset_identity_not_only_ticker(self):
        row={"symbol":"JCTUSDT","baseAsset":"JCT","quoteAsset":"USDT","status":"1","isSpotTradingAllowed":True,"fullName":"Janction"}
        self.assertTrue(market_evidence(COHORT[1],{"symbols":[row]})["confirmed"])
        self.assertFalse(market_evidence(COHORT[1],{"symbols":[{**row,"isSpotTradingAllowed":False}]})["confirmed"])
        self.assertFalse(market_evidence(COHORT[1],{"symbols":[{**row,"fullName":"Different asset"}]})["confirmed"])
        gate={"id":"KYO_USDT","base":"KYO","quote":"USDT","base_name":"Kyo Finance","trade_status":"tradable"}
        self.assertTrue(market_evidence(COHORT[2],gate)["confirmed"])
        self.assertFalse(market_evidence(COHORT[2],{**gate,"trade_status":"untradable"})["confirmed"])
        self.assertFalse(market_evidence(COHORT[2],{**gate,"base_name":"Same ticker other coin"})["confirmed"])


if __name__=="__main__":unittest.main()
