from typing import Literal
from pydantic import Field, model_validator
from app.domain import StrictModel


FEATURES={
    "price_return_1h_pct":("1시간 가격 변화","%"),
    "price_return_4h_pct":("4시간 가격 변화","%"),
    "volume_ratio_4h":("4시간 거래량 / 이전 24시간의 4시간 환산 거래량","배"),
    "distance_vwap_pct":("24시간 VWAP와의 가격 차이","%"),
    "oi_change_4h_pct":("같은 선물의 4시간 OI 변화","%"),
    "oi_rebound_24h_pct":("이전 24시간 OI 저점 대비 회복","%"),
    "funding_8h_bps":("8시간 환산 펀딩","bp"),
    "short_liquidation_1h_usdt":("관측한 Bybit 숏 청산 명목액","USDT"),
}
FeatureName=Literal["price_return_1h_pct","price_return_4h_pct","volume_ratio_4h","distance_vwap_pct","oi_change_4h_pct","oi_rebound_24h_pct","funding_8h_bps","short_liquidation_1h_usdt"]


class Clause(StrictModel):
    feature:FeatureName
    operator:Literal[">=","<=",">","<"]
    threshold:float=Field(ge=-1e12,le=1e12,allow_inf_nan=False)


class Hypothesis(StrictModel):
    name:str=Field(min_length=2,max_length=100)
    narrative:str=Field(min_length=5,max_length=2000)
    clauses:list[Clause]=Field(min_length=1,max_length=8)
    counter_evidence:str=Field(default="일반 거래·유동성 재배치로도 나타날 수 있습니다.",max_length=500)


class CompileRequest(StrictModel):
    narrative:str=Field(min_length=10,max_length=3000)


class BacktestRequest(StrictModel):
    asset_id:str=Field(min_length=1,max_length=100,pattern=r"^[a-zA-Z0-9_-]+$")
    rule_id:str=Field(min_length=1,max_length=100,pattern=r"^[a-zA-Z0-9_-]+$")


DEFAULT_RULES=[
    {"id":"price_volume","version":1,"name":"가격·거래량 동반 급증","narrative":"4시간 가격 25% 이상 상승과 이전 24시간 대비 거래량 3배 이상을 함께 관측합니다.",
     "clauses":[{"feature":"price_return_4h_pct","operator":">=","threshold":25},{"feature":"volume_ratio_4h","operator":">=","threshold":3}],
     "counter_evidence":"신규 상장·공지·시장 전체 급등도 원인일 수 있습니다. 권한 행사나 자금 주체를 증명하지 않습니다."},
    {"id":"leverage_build","version":1,"name":"양펀딩·OI 동반 상승","narrative":"가격 상승과 OI 증가, 높은 양의 펀딩이 같은 시간대에 나타나는 가설입니다.",
     "clauses":[{"feature":"price_return_4h_pct","operator":">=","threshold":10},{"feature":"oi_change_4h_pct","operator":">=","threshold":10},{"feature":"funding_8h_bps","operator":">=","threshold":5}],
     "counter_evidence":"펀딩·OI는 포지션 혼잡의 관측값입니다. 상승 지속이나 고점·세력 개입을 확정하지 않습니다."},
    {"id":"oi_rebuild","version":1,"name":"OI 회복과 재상승","narrative":"OI가 24시간 저점에서 회복하는 동안 가격·VWAP 이탈이 함께 커지는지 관찰합니다.",
     "clauses":[{"feature":"oi_rebound_24h_pct","operator":">=","threshold":15},{"feature":"oi_change_4h_pct","operator":">=","threshold":5},{"feature":"price_return_4h_pct","operator":">=","threshold":5},{"feature":"distance_vwap_pct","operator":">=","threshold":3}],
     "counter_evidence":"청산 이력이 연결되지 않으면 숏스퀴즈 이후 재축적이라고 부르지 않습니다."},
    {"id":"sharp_sell","version":1,"name":"가격 급락·거래량 확대","narrative":"4시간 20% 이상 하락에 거래량 확대가 동반되는 구간을 표시합니다.",
     "clauses":[{"feature":"price_return_4h_pct","operator":"<=","threshold":-20},{"feature":"volume_ratio_4h","operator":">=","threshold":2}],
     "counter_evidence":"거래소 가격 하락만으로 DEX 덤핑이나 특정 지갑 매도를 주장하지 않습니다."},
]
