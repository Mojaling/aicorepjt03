"""출처가 연결한 역사적 트랜잭션의 확인 결과를 보존한다. 누락을 재구성하지 않는다."""
import json
import sys
from datetime import datetime,timezone
from pathlib import Path

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from app.config import PROJECT_ROOT,get_settings
from app.tools.etherscan import EtherscanClient
from app.monitoring.collector import TOPICS,decode_log
from app.monitoring.patterns import references


def main():
    client=EtherscanClient(get_settings())
    outputs=[]
    for case in references():
        receipts=[]
        for tx_hash in case["reference_transaction_hashes"]:
            response=client._request("proxy","eth_getTransactionReceipt",txhash=tx_hash)
            record={"transaction_hash":tx_hash,"source":"Etherscan eth_getTransactionReceipt","found":False,"decoded_events":[]}
            if response.ok and isinstance(response.data,dict) and response.data.get("transactionHash","").lower()==tx_hash.lower():
                receipt=response.data
                record.update(found=True,block_number=int(receipt["blockNumber"],16),status=receipt.get("status"),from_address=receipt.get("from"),to_address=receipt.get("to"),raw_logs=receipt.get("logs",[]))
                for row in receipt.get("logs",[]):
                    if row.get("topics") and row["topics"][0].lower() in TOPICS:
                        try:record["decoded_events"].append(decode_log(row,row["address"].lower(),record["block_number"],record["block_number"]))
                        except ValueError:record.setdefault("limitations",[]).append("일부 표준 이벤트의 인자를 검증하지 못했습니다.")
            else:record["unavailable_code"]=response.error.code if not response.ok else "NO_VERIFIED_RECEIPT"
            receipts.append(record)
        outputs.append({"case_id":case["id"],"case_chain_id":case["chain_id"],"source":case["source"],"receipts":receipts,
                        "notice":"확인된 참조 거래만 보존하며 사건 전체 원본 그래프나 유죄/정상 학습 데이터라고 주장하지 않습니다."})
    path=PROJECT_ROOT/"references"/"verified-receipts.json"
    path.write_text(json.dumps({"verified_at":datetime.now(timezone.utc).isoformat(),"cases":outputs},ensure_ascii=False,indent=2),encoding="utf-8")
    print(json.dumps([{"case":item["case_id"],"found":sum(r["found"] for r in item["receipts"]),"decoded_events":sum(len(r["decoded_events"]) for r in item["receipts"])} for item in outputs]))


if __name__=="__main__":main()
