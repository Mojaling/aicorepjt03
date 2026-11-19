import json
import unittest
from datetime import datetime, timezone
from unittest.mock import Mock, patch

import requests
from fastapi.testclient import TestClient

from app.analysis import build_analysis
from app.config import Settings
from app.main import app, get_client, get_runtime
from app.schemas import AnalyzeRequest, ContractData, Failure, Success, failure
from app.tools.etherscan import API_URL, EtherscanClient, token_amount

TOKEN = "0x" + "a" * 40
OTHER = "0x" + "b" * 40
HASH = "0x" + "c" * 64
NOW = datetime(2026, 11, 18, 3, 0, tzinfo=timezone.utc)
END = int(NOW.timestamp())
START = END - 24 * 3600


def http_result(result, *, status="1", message="OK", http_status=200):
    response = Mock(status_code=http_status)
    response.json.return_value = {"status": status, "message": message, "result": result}
    return response


def event(*, timestamp=END - 100, value="123456789012345678901234567890", **changes):
    return {
        "blockNumber": "150", "timeStamp": str(timestamp), "hash": HASH,
        "contractAddress": TOKEN, "from": OTHER, "to": TOKEN,
        "value": value, "tokenDecimal": "18", **changes,
    }


def client(**changes):
    return EtherscanClient(Settings(api_key="private-test-key", request_interval_seconds=0, **changes))


def transfer_result(rows, **settings):
    with patch("app.tools.etherscan.requests.get", side_effect=[
        http_result("100"), http_result("200"), http_result(rows),
    ]):
        return client(**settings).get_recent_transfers(TOKEN, now=NOW)


class ProviderTests(unittest.TestCase):
    def test_v2_chain_authentication_and_exact_quantity(self):
        with patch("app.tools.etherscan.requests.get", return_value=http_result([])) as get:
            result = client()._request("account", "tokentx", contractaddress=TOKEN)
        self.assertTrue(result.ok)
        self.assertEqual(get.call_args.args[0], API_URL)
        self.assertEqual(get.call_args.kwargs["params"]["chainid"], 1)
        self.assertEqual(get.call_args.kwargs["params"]["apikey"], "private-test-key")
        self.assertFalse(get.call_args.kwargs["allow_redirects"])
        self.assertEqual(token_amount(123456789012345678901234567890, 18), "123456789012.34567890123456789")
        self.assertEqual(token_amount(1, 255), "0." + "0" * 254 + "1")

    def test_missing_key_does_not_call_network(self):
        with patch("app.tools.etherscan.requests.get") as get:
            result = EtherscanClient(Settings()).get_recent_transfers(TOKEN, now=NOW)
        self.assertEqual(result.error.code, "MISSING_API_KEY")
        get.assert_not_called()

    def test_empty_result_is_distinct_from_failure(self):
        with patch("app.tools.etherscan.requests.get", return_value=http_result(
            [], status="0", message="No transactions found"
        )):
            self.assertEqual(client()._request("account", "tokentx").data, [])
        with patch("app.tools.etherscan.requests.get", return_value=http_result(
            [], status="0", message="NOTOK"
        )):
            self.assertIsInstance(client()._request("account", "tokentx"), Failure)

    def test_upstream_failures_are_typed_and_do_not_expose_key(self):
        cases = [
            (http_result("Invalid API Key", status="0"), "INVALID_API_KEY"),
            (http_result("Max rate limit reached", status="0"), "RATE_LIMITED"),
            (http_result("Free API access is not supported for this chain. Please upgrade your api plan", status="0"), "PLAN_REQUIRED"),
            (http_result("Query Timeout occurred", status="0"), "UPSTREAM_TIMEOUT"),
            (http_result("private-test-key", status="0"), "UPSTREAM_ERROR"),
            (http_result([], http_status=301), "UPSTREAM_REDIRECT"),
            (http_result([], http_status=429), "RATE_LIMITED"),
            (http_result([], http_status=500), "UPSTREAM_HTTP_ERROR"),
        ]
        for response, code in cases:
            with self.subTest(code=code), patch("app.tools.etherscan.requests.get", return_value=response):
                result = client()._request("account", "tokentx")
                self.assertEqual(result.error.code, code)
                self.assertNotIn("private-test-key", result.model_dump_json())

    def test_timeout_network_and_html_failures(self):
        for exc, code in [
            (requests.Timeout("private-test-key"), "UPSTREAM_TIMEOUT"),
            (requests.ConnectionError("private-test-key"), "UPSTREAM_UNAVAILABLE"),
        ]:
            with self.subTest(code=code), patch("app.tools.etherscan.requests.get", side_effect=exc):
                result = client()._request("account", "tokentx")
                self.assertEqual(result.error.code, code)
                self.assertNotIn("private-test-key", result.model_dump_json())
        response = Mock(status_code=200)
        response.json.side_effect = ValueError("HTML")
        with patch("app.tools.etherscan.requests.get", return_value=response):
            self.assertEqual(client()._request("account", "tokentx").error.code, "INVALID_RESPONSE")

    def test_time_boundaries_are_filtered_and_same_transaction_events_preserved(self):
        result = transfer_result([
            event(timestamp=START - 1), event(timestamp=START),
            event(timestamp=END), event(timestamp=END + 1),
        ])
        self.assertTrue(result.data.complete)
        self.assertEqual(len(result.data.transfers), 2)
        self.assertEqual(result.data.transfers[0].timestamp, START)
        self.assertEqual(result.data.transfers[1].timestamp, END)
        self.assertEqual(result.data.transfers[0].transaction_hash, result.data.transfers[1].transaction_hash)

    def test_pagination_collects_pages_with_fixed_block_range(self):
        with patch("app.tools.etherscan.requests.get", side_effect=[
            http_result("100"), http_result("200"),
            http_result([event(), event(timestamp=END - 99)]), http_result([]),
        ]) as get:
            result = client(page_size=2).get_recent_transfers(TOKEN, now=NOW)
        self.assertEqual(result.data.pages_fetched, 2)
        self.assertTrue(result.data.complete)
        self.assertEqual(len(result.data.transfers), 2)
        for call in get.call_args_list[2:]:
            self.assertEqual(call.kwargs["params"]["startblock"], 100)
            self.assertEqual(call.kwargs["params"]["endblock"], 200)

    def test_page_cap_never_claims_full_24h_coverage(self):
        result = transfer_result([event()], page_size=1, max_pages=1)
        self.assertFalse(result.data.complete)
        self.assertTrue(any("하한" in limit for limit in result.data.limitations))

    def test_error_on_later_page_does_not_claim_zero_or_full_coverage(self):
        with patch("app.tools.etherscan.requests.get", side_effect=[
            http_result("100"), http_result("200"), http_result([event()]),
            http_result("Max rate limit reached", status="0"),
        ]):
            result = client(page_size=1).get_recent_transfers(TOKEN, now=NOW)
        self.assertIsInstance(result, Failure)
        self.assertEqual(result.error.code, "RATE_LIMITED")

    def test_repeated_page_is_not_double_counted(self):
        with patch("app.tools.etherscan.requests.get", side_effect=[
            http_result("100"), http_result("200"), http_result([event()]), http_result([event()]),
        ]):
            result = client(page_size=1).get_recent_transfers(TOKEN, now=NOW)
        self.assertEqual(result.error.code, "INVALID_RESPONSE")

    def test_invalid_transfer_values_fail_closed(self):
        for changes in [
            {"value": "-1"}, {"value": str(2**256)}, {"value": 1.5},
            {"tokenDecimal": "256"}, {"contractAddress": OTHER}, {"hash": "wrong"},
        ]:
            with self.subTest(changes=changes):
                self.assertEqual(transfer_result([event(**changes)]).error.code, "INVALID_RESPONSE")
        result = transfer_result([event(), event(tokenDecimal="6")])
        self.assertEqual(result.error.code, "INVALID_RESPONSE")

    def test_unverified_source_is_metadata_not_a_failed_query(self):
        with patch("app.tools.etherscan.requests.get", return_value=http_result([
            {"SourceCode": "", "ABI": "Contract source code not verified", "Proxy": "0"}
        ])):
            result = client().get_contract_source(TOKEN)
        self.assertTrue(result.ok)
        self.assertFalse(result.data.source_verified)

    def test_malformed_contract_does_not_claim_unverified(self):
        for row in [{}, {"SourceCode": "x", "Proxy": []}, {"SourceCode": "x", "ContractName": {}}]:
            with self.subTest(row=row), patch("app.tools.etherscan.requests.get", return_value=http_result([row])):
                self.assertEqual(client().get_contract_source(TOKEN).error.code, "INVALID_RESPONSE")


class AnalysisTests(unittest.TestCase):
    def test_unknown_required_metrics_override_observed_signal(self):
        result = build_analysis(
            AnalyzeRequest(token_address=TOKEN, large_transfer_min_amount="1"),
            transfer_result([event(value="2000000000000000000"), event(value="3000000000000000000")]),
            Success(data=ContractData(
                token_address=TOKEN, queried_at=NOW, source_verified=True,
                contract_name="Token", is_proxy=False, implementation_address=None, raw={},
            )), NOW,
        )
        self.assertEqual(result.status, "판정 불가")
        self.assertEqual(result.rationale[1].status, "관찰 필요")
        self.assertEqual(result.rationale[1].value["observed_large_transfer_event_count"], 2)
        self.assertEqual(result.rationale[1].value["observed_large_transfer_transaction_count"], 1)
        self.assertEqual(result.rationale[1].value["observed_large_transfer_total_amount"], "5")
        self.assertEqual(result.rationale[3].status, "판정 불가")
        self.assertTrue(result.observed_signals)

    def test_no_threshold_is_not_invented(self):
        result = build_analysis(
            AnalyzeRequest(token_address=TOKEN), transfer_result([event()]),
            failure("MISSING_API_KEY", "키 없음"), NOW,
        )
        self.assertEqual(result.rationale[1].status, "판정 불가")
        self.assertIsNone(result.rationale[1].value["observed_large_transfer_event_count"])

    def test_unavailable_data_is_not_zero(self):
        error = failure("PLAN_REQUIRED", "요금제 확인 필요")
        result = build_analysis(AnalyzeRequest(token_address=TOKEN), error, error, NOW)
        self.assertEqual(result.status, "판정 불가")
        self.assertTrue(all(metric.value is None for metric in result.rationale))
        self.assertEqual(result.observed_signals, [])

    def test_partial_data_stays_unknown_even_without_large_events(self):
        result = build_analysis(
            AnalyzeRequest(token_address=TOKEN, large_transfer_min_amount="999999999999"),
            transfer_result([event()], page_size=1, max_pages=1),
            failure("UPSTREAM_ERROR", "조회 실패"), NOW,
        )
        self.assertEqual(result.rationale[1].status, "판정 불가")
        self.assertFalse(result.rationale[1].value["complete"])


class ApiTests(unittest.TestCase):
    def setUp(self):
        app.dependency_overrides[get_client] = lambda: EtherscanClient(Settings())
        self.runtime = Mock()
        self.runtime.registry.tools = {name: None for name in ["get_token_transfers", "get_contract_source"]}
        self.runtime.registry.call.return_value = failure("MISSING_API_KEY", "test")
        app.dependency_overrides[get_runtime] = lambda: self.runtime
        self.api = TestClient(app)

    def tearDown(self):
        self.api.close()
        app.dependency_overrides.clear()

    def test_health_and_swagger_do_not_need_a_key(self):
        self.assertEqual(self.api.get("/health").status_code, 200)
        self.assertEqual(self.api.get("/docs").status_code, 200)
        self.assertEqual(self.api.get("/openapi.json").status_code, 200)

    def test_validation_and_missing_credentials_use_error_envelope(self):
        for route in [f"/api/tokens/wrong/transfers", f"/api/tokens/{TOKEN}/transfers?hours=0"]:
            response = self.api.get(route)
            self.assertEqual(response.status_code, 422)
            self.assertEqual(response.json()["error"]["code"], "VALIDATION_ERROR")
        response = self.api.get(f"/api/tokens/{TOKEN}/transfers")
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json()["error"]["code"], "MISSING_API_KEY")

    def test_analysis_without_key_is_an_explicit_unknown_report(self):
        response = self.api.post("/api/analyze", json={"token_address": TOKEN})
        self.assertEqual(response.status_code, 200)
        data = response.json()["data"]
        self.assertEqual(data["status"], "판정 불가")
        self.assertEqual(len(data["rationale"]), 4)
        self.assertIn("MISSING_API_KEY", json.dumps(data, ensure_ascii=False))
        self.assertIn("투자 조언", data["notice"])

    def test_invalid_thresholds_and_extra_fields_are_rejected(self):
        for value in ["NaN", "Infinity", "0", "-1", "1e100"]:
            response = self.api.post("/api/analyze", json={"token_address": TOKEN, "large_transfer_min_amount": value})
            self.assertEqual(response.status_code, 422)
        self.assertEqual(self.api.post("/api/analyze", json={"token_address": TOKEN, "chain_id": 1}).status_code, 422)


if __name__ == "__main__":
    unittest.main()
