"""Read-only optional historical TVL verification; never logs credentials or raw errors."""
import json
import sys
import time
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from app.config import get_settings
from app.runtime import Runtime
from app.detector.dex import inspect_v4


if __name__=='__main__':
    runtime=Runtime(get_settings());inspector=runtime.detector.onchain;_,rpc=inspector.chains[1]
    address='0xfed863b6a995be69c2bbc5089bcda5414793ce24'
    try:
        pools=runtime.market.get_pools(address,chain_id=1,include_pool_ids=True)
        observation=rpc.observe(address)
        if not pools.ok or not observation.ok:raise RuntimeError('RPC_OR_POOL_UNAVAILABLE')
        value=inspector.history.fetch(1,address,pools.data['pools'],rpc,observation.data)
        if value.get('initialization_block') is not None:
            for pool in pools.data['pools']:
                if pool['pool_address']==value['pool']:
                    pool['initialization_block']=value['initialization_block'];pool['verified_pool_key']=value.get('pool_key')
        dex=inspect_v4(rpc,1,address,pools.data['pools'],observation.data,inspector.boundary,runtime.detector.store)
        result={'checked_at':time.time(),'key_configured':bool(runtime.settings.graph_api_key.get_secret_value()),'token':address,'chain_id':1,'history':value,'dex':dex}
        Path('docs/validation/history-live.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
        print(json.dumps({'history_state':value['state'],'stage':value.get('error_stage'),'points':len(value.get('points',value.get('hours',[]))),'comparisons':value.get('comparisons',[]),'dex_state':dex['state'],'swaps':dex.get('swap_count')},ensure_ascii=True),flush=True)
    finally:runtime.executor.shutdown(wait=False)
