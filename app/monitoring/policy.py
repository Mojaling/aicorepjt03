from decimal import Decimal

from pydantic import Field

from app.domain import StrictModel
from app.schemas import TokenAddress


class MonitorInput(StrictModel):
    token_address: TokenAddress


POLICY={
    "version":"observation-v1",
    "top10_percent":"50",
    "large_transfer_supply_percent":"1",
    "liquidity_drop_percent":"20",
    "volume_drop_percent":"30",
    "history_hours":[1,24],
    "description":"서비스 운영 기본 관찰 기준입니다. 사용자가 입력할 필요가 없으며, 범죄 예측 임계값으로 검증한 수치가 아닙니다.",
}


ZERO="0x"+"0"*40


def percent(numerator,denominator):
    if denominator is None or Decimal(denominator)<=0:return None
    from decimal import localcontext
    with localcontext() as context:
        context.prec=180
        return format(Decimal(numerator)/Decimal(denominator)*100,"f")
