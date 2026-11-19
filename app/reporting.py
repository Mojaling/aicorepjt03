from datetime import datetime, timedelta
from decimal import Decimal, localcontext

from app.analysis import build_analysis
from app.domain import Conditions
from app.schemas import AnalyzeRequest, ContractData, Metric, Success, TransferData, failure


def comparison_tolerance_seconds(hours: int) -> int:
    """목표 시점보다 이전인 자료만 사용하며 오차는 기간의 5%, 최대 1시간이다."""
    return min(3600, int(hours * 3600 * 0.05))


def valid_baseline(baseline: dict | None, conditions: Conditions, pool: dict, as_of: datetime) -> bool:
    if not baseline or baseline.get("token_address") != conditions.token_address or baseline.get("pool_address") != pool["pool_address"]:
        return False
    try:
        observed = datetime.fromisoformat(baseline["observed_at"])
        target = as_of - timedelta(hours=conditions.criteria.comparison_hours)
        return observed.utcoffset() is not None and 0 <= (target - observed).total_seconds() <= comparison_tolerance_seconds(conditions.criteria.comparison_hours)
    except (KeyError, TypeError, ValueError):
        return False


def build_report(conditions: Conditions, results: dict, pool: dict | None, baseline: dict | None, as_of: datetime) -> dict:
    """숫자·판정은 규칙으로 계산한다. LLM이나 제공자의 사기/안전 라벨을 가져오지 않는다."""
    transfer = results.get("get_token_transfers")
    contract = results.get("get_contract_source")
    transfer_result = Success(data=TransferData.model_validate(transfer["data"])) if transfer and transfer["ok"] else failure(
        (transfer or {}).get("error", {}).get("code", "NOT_QUERIED"),
        (transfer or {}).get("error", {}).get("message", "전송 조회를 선택하지 않았습니다."),
    )
    contract_result = Success(data=ContractData.model_validate(contract["data"])) if contract and contract["ok"] else failure(
        (contract or {}).get("error", {}).get("code", "NOT_QUERIED"),
        (contract or {}).get("error", {}).get("message", "컨트랙트 조회를 선택하지 않았습니다."),
    )
    report = build_analysis(AnalyzeRequest(
        token_address=conditions.token_address,
        large_transfer_min_amount=conditions.criteria.large_transfer_amount,
    ), transfer_result, contract_result, as_of)
    security = results.get("get_token_security")
    security_data = security.get("data") if security and security["ok"] else None
    if security_data:
        with localcontext() as ctx:
            ctx.prec = 200
            concentration = sum(Decimal(item["share"]) for item in security_data["holders"]) * 100
        threshold = conditions.criteria.top10_percent
        status = "판정 불가"
        limits = list(security_data["limitations"])
        if threshold is None:
            limits.append("상위 주소 집중도의 사용자 지정 관찰 기준이 없습니다.")
        if threshold is not None and security_data["holders_complete"]:
            status = "관찰 필요" if concentration >= threshold else "정상"
        if threshold is not None and concentration >= threshold:
            report.observed_signals.append(f"GoPlus가 반환한 상위 주소의 보유 비율 합계는 {concentration:f}%로 사용자 기준 {threshold:f}% 이상입니다.")
        report.rationale[0] = Metric(
            name="상위 보유자 집중도", status=status,
            value={"observed_percent": format(concentration, "f"), "holders": security_data["holders"],
                   "complete": security_data["holders_complete"], "source": "GoPlus", "queried_at": security_data["queried_at"]},
            criterion=f"사용자 기준: 상위 10개 주소 합계 {threshold:f}% 이상" if threshold is not None else "관찰 기준 미지정",
            limitations=limits + ["LP·거래소·소각 주소를 임의로 제외하지 않은 원본 주소 기준입니다. 주소 수는 실제 운영 주체 수가 아닙니다."],
        )
        permissions = security_data["permissions"]
        report.rationale[3].value = {
            **(report.rationale[3].value or {}), "provider": "GoPlus",
            "owner_address": security_data["owner_address"], "owner_address_known": security_data["owner_address_known"],
            "provider_flags": permissions, "goplus_queried_at": security_data["queried_at"],
        }
        report.rationale[3].limitations = [
            "GoPlus의 owner·기능 정보와 Etherscan 소스 메타데이터를 확인한 범위입니다.",
            "실제 역할 보유자·멀티시그·프록시 구현체 전체 권한을 검증하지 않아 권한 집중은 판정 불가입니다.",
        ]
        unknown = [key for key, value in permissions.items() if value is None]
        if unknown:
            report.rationale[3].limitations.append("GoPlus 누락 항목: " + ", ".join(unknown))
        for field, label in (("is_mintable", "민팅"), ("transfer_pausable", "전송 일시정지"), ("owner_change_balance", "잔액 변경")):
            if permissions.get(field) is True:
                report.observed_signals.append(f"GoPlus가 {label} 관련 기능을 존재하는 것으로 반환했습니다. 실제 행사 가능 권한은 별도 확인이 필요합니다.")
    else:
        code = (security or {}).get("error", {}).get("code", "NOT_QUERIED")
        report.rationale[0].limitations = [f"상위 보유자 조회 불가 [{code}]. 누락값을 0으로 대체하지 않습니다."]

    criteria = conditions.criteria
    value = None
    limits = ["선택한 한 풀의 관찰 값이며 토큰의 전체 DEX 유동성을 의미하지 않습니다."]
    status = "판정 불가"
    if pool:
        baseline = baseline if valid_baseline(baseline, conditions, pool, as_of) else None
        value = {"pool_address": pool["pool_address"], "source": "DEX Screener", "current_liquidity_usd": pool["liquidity_usd"],
                 "current_volume_h24": pool["volume_h24"], "baseline": baseline, "comparison_hours": criteria.comparison_hours,
                 "baseline_target_at": (as_of - timedelta(hours=criteria.comparison_hours)).isoformat(),
                 "baseline_tolerance_seconds": comparison_tolerance_seconds(criteria.comparison_hours),
                 "actual_comparison_seconds": (as_of - datetime.fromisoformat(baseline["observed_at"])).total_seconds() if baseline else None,
                 "liquidity_drop_percent": None, "volume_drop_percent": None}
        checks = []
        if baseline:
            for key, field, threshold in (("liquidity_usd", "liquidity_drop_percent", criteria.liquidity_drop_percent),
                                          ("volume_h24", "volume_drop_percent", criteria.volume_drop_percent)):
                current, previous = pool.get(key), baseline.get(key)
                if current is not None and previous is not None and Decimal(previous) > 0:
                    with localcontext() as ctx:
                        ctx.prec = 100
                        drop = (Decimal(previous) - Decimal(current)) / Decimal(previous) * 100
                    value[field] = format(drop, ".4f")
                    if threshold is not None:
                        checks.append(drop >= threshold)
                        if drop >= threshold:
                            report.observed_signals.append(f"해당 풀의 {key} 값이 저장된 비교 시점 대비 {drop:.2f}% 감소했습니다. 사용자 관찰 기준은 {threshold:f}%입니다.")
                elif threshold is not None:
                    limits.append(f"{key}의 현재/과거 값이 없거나 과거 값이 0이어서 감소율을 계산할 수 없습니다.")
            requested_count = sum(item is not None for item in (criteria.liquidity_drop_percent, criteria.volume_drop_percent))
            if requested_count and len(checks) == requested_count:
                status = "관찰 필요" if any(checks) else "정상"
        else:
            limits.append(f"동일 토큰·풀의 {criteria.comparison_hours}시간 전 비교 시점부터 이전 {comparison_tolerance_seconds(criteria.comparison_hours)}초 이내 자료가 없습니다. 급감을 확정하지 않습니다.")
        limits.append("비교 시점 오차는 요청 기간의 5%, 최대 1시간입니다. 실제 비교 간격과 과거 조회 시각을 근거 값에 기록합니다.")
        limits.append("거래량은 두 조회 시점의 최근 24시간 이동 합계 비교입니다. 조회 간격이 24시간 미만이면 집계 구간이 겹칩니다.")
        limits.append("달러 표시 유동성 감소는 가격 변동의 영향도 받으므로 실제 인출로 단정하지 않습니다.")
    else:
        limits.append("관찰할 풀을 확인하지 못했습니다.")
    if criteria.liquidity_drop_percent is None and criteria.volume_drop_percent is None:
        limits.append("거래량·유동성 감소의 사용자 지정 관찰 기준이 없습니다.")
    specified = []
    if criteria.liquidity_drop_percent is not None:
        specified.append(f"유동성 {criteria.liquidity_drop_percent:f}% 이상 감소")
    if criteria.volume_drop_percent is not None:
        specified.append(f"거래량 {criteria.volume_drop_percent:f}% 이상 감소")
    report.rationale[2] = Metric(
        name="거래량 또는 유동성 급감", status=status, value=value,
        criterion=f"{criteria.comparison_hours}시간 전 동일 풀과 비교. " + (" / ".join(specified) if specified else "관찰 기준 미지정."),
        limitations=limits,
    )
    from app.analysis import aggregate_status
    report.status = aggregate_status(report.rationale)
    report.data_limitations = list(dict.fromkeys(limit for metric in report.rationale for limit in metric.limitations))
    report.data_limitations += ["출처별 조회·인덱싱 시점이 다르며 동일 블록의 스냅샷이 아닙니다."]
    report.data_limitations += ["현재 풀·권한 정보와 최근 24시간 전송 조회 결과입니다. 계획에 지정한 미래 날짜의 상태를 이미 확인한 결과가 아닙니다."]
    report.source = "Etherscan · GoPlus · DEX Screener"
    return report.model_dump(mode="json")
