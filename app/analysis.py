"""조회 사실만 조합하는 1차 규칙 기반 응답. LLM이나 Agent를 호출하지 않는다."""

from datetime import datetime
from decimal import Decimal

from app.schemas import AnalysisData, AnalyzeRequest, ContractData, Failure, Metric, Status, Success, TransferData
from app.tools.etherscan import token_amount

NOTICE = "이 결과는 투자 조언이나 범죄·사기 판단이 아닌 공개 데이터 기반 참고 정보입니다."


def aggregate_status(metrics: list[Metric]) -> Status:
    # 일부 신호가 있더라도 필수 지표가 부족하면 전체 결과는 판정 불가다.
    if not metrics or any(metric.status == "판정 불가" for metric in metrics):
        return "판정 불가"
    if any(metric.status == "관찰 필요" for metric in metrics):
        return "관찰 필요"
    return "정상"


def build_analysis(
    request: AnalyzeRequest,
    transfers: Success[TransferData] | Failure,
    contract: Success[ContractData] | Failure,
    as_of: datetime,
) -> AnalysisData:
    signals: list[str] = []
    metrics = [Metric(
        name="상위 보유자 집중도", status="판정 불가", value=None,
        criterion="상위 N개 주소의 보유량 / 동일 시점 총공급량. N과 관찰 임계값 필요.",
        limitations=["이 보고서 입력에는 상위 보유자·총공급량 조회 결과가 없습니다."],
    )]

    threshold = request.large_transfer_min_amount
    criterion = (
        f"사용자 지정 기준: 이벤트당 {format(threshold, 'f')} 토큰 이상. 해당 이벤트가 1건 이상이면 관찰 필요."
        if threshold is not None
        else "대량 전송의 토큰 수량 기준이 지정되지 않아 대량 여부를 평가할 수 없습니다."
    )
    if isinstance(transfers, Failure):
        metrics.append(Metric(
            name="최근 24시간 대량 전송", status="판정 불가", value=None, criterion=criterion,
            limitations=[f"전송 조회 실패 [{transfers.error.code}]: {transfers.error.message}"],
        ))
    else:
        data = transfers.data
        events = data.transfers
        decimals = events[0].token_decimals if events else 0
        values = {
            "window_start": data.window_start.isoformat(),
            "window_end": data.window_end.isoformat(),
            "complete": data.complete,
            "observed_transfer_event_count": len(events),
            "observed_transaction_count": len({event.transaction_hash for event in events}),
            "observed_total_amount": token_amount(sum(int(event.raw_value) for event in events), decimals),
            "large_transfer_min_amount": format(threshold, "f") if threshold is not None else None,
            "observed_large_transfer_event_count": None,
            "observed_large_transfer_transaction_count": None,
            "observed_large_transfer_total_amount": None,
            "sample_transfers": [{"transaction_hash": event.transaction_hash, "amount": event.amount,
                                  "timestamp": event.timestamp, "explorer_url": event.explorer_url} for event in events[:5]],
        }
        status: Status = "판정 불가"
        limits = list(data.limitations)
        if threshold is not None:
            large = [event for event in events if Decimal(event.amount) >= threshold]
            amount = token_amount(sum(int(event.raw_value) for event in large), decimals)
            values.update(
                observed_large_transfer_event_count=len(large),
                observed_large_transfer_transaction_count=len({event.transaction_hash for event in large}),
                observed_large_transfer_total_amount=amount,
            )
            if data.complete:
                status = "관찰 필요" if large else "정상"
            if large:
                scope = "최근 24시간" if data.complete else "최근 24시간 중 조회된 범위"
                signals.append(f"{scope}에서 사용자 지정 수량 기준 이상의 전송 이벤트 {len(large)}건, 합계 {amount} 토큰을 확인했습니다.")
        else:
            limits.append("large_transfer_min_amount가 지정되지 않았습니다.")
        metrics.append(Metric(
            name="최근 24시간 대량 전송", status=status,
            value=values, criterion=criterion, limitations=limits,
        ))

    metrics.append(Metric(
        name="거래량 또는 유동성 급감", status="판정 불가", value=None,
        criterion="동일 DEX 풀·동일 단위의 현재/비교 기간 거래량 또는 유동성 감소율과 관찰 임계값 필요.",
        limitations=[
            "이 보고서 입력에는 DEX 거래량·유동성 비교 시계열이 없습니다.",
            "토큰 전송량을 DEX 거래량이나 유동성으로 대체하지 않습니다.",
        ],
    ))

    if isinstance(contract, Failure):
        contract_value = None
        contract_limits = [f"컨트랙트 조회 실패 [{contract.error.code}]: {contract.error.message}"]
    else:
        contract_value = {
            "source_verified": contract.data.source_verified,
            "is_proxy": contract.data.is_proxy,
            "implementation_address": contract.data.implementation_address,
            "queried_at": contract.data.queried_at.isoformat(),
        }
        contract_limits = ["소스 검증·프록시 정보만 조회했습니다. 실제 owner/admin, 역할 보유자, 멀티시그 및 구현 컨트랙트 권한은 확인하지 않았습니다."]
        if not contract.data.source_verified:
            signals.append("탐색기 응답에서 검증된 컨트랙트 소스 코드를 확인하지 못했습니다.")
    metrics.append(Metric(
        name="컨트랙트 권한 집중", status="판정 불가", value=contract_value,
        criterion="실제 관리·민팅·일시정지·업그레이드 권한과 권한 보유 주소 확인 필요. 소스 검증만으로 확정 불가.",
        limitations=contract_limits,
    ))

    limits = list(dict.fromkeys(limit for metric in metrics for limit in metric.limitations))
    limits.append("전송 집계 종료 시점과 컨트랙트 메타데이터 조회 시점은 서로 다를 수 있습니다.")
    return AnalysisData(
        token_address=request.token_address, as_of=as_of,
        status=aggregate_status(metrics), observed_signals=signals,
        rationale=metrics, data_limitations=limits, notice=NOTICE,
    )

