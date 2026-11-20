"""Read-only live rotating market scan. No historical success is presented as live profit."""
import json
import argparse
import sys
import time
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from app.config import get_settings
from app.runtime import Runtime

if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--rescore',action='store_true');args=parser.parse_args()
    runtime=Runtime(get_settings());service=runtime.detector
    original=service.store.control()['enabled']
    service.store.control(True)
    # Stream and chain collection have their own evidence. This run verifies
    # discovery, rotation, actual spot/derivative fetches and case matching only.
    service.stream.configure=lambda symbols:None
    progress=service.store.progress;service.store.progress=lambda message:(progress(message),print(message,flush=True))
    try:
        if not args.rescore:
            if not service.store.claim():raise SystemExit('Another market collector holds the lease')
            for batch in range(5):
                service.cycle(include_chain=False)
                print('BATCH',batch+1,'cursor',service.store.control().get('scan_cursor'),flush=True)
        candidates=service.candidates()
        output={'checked_at':time.time(),'scope':'Actual public market API observations, re-scored with the current library. Each candidate retains its original observation timestamp. Chain/stream refresh excluded from this check',
                'library':service.patterns.status(),'candidates':candidates,'control':service.store.control()}
        Path('docs/validation/pattern-live.json').write_text(json.dumps(output,ensure_ascii=False,indent=2,allow_nan=False),encoding='utf-8')
        print(json.dumps({'assets':len(candidates),'current_pattern_alerts':sum(a['active'] and not a['stale'] and a['pattern'].get('matched',False) for a in candidates),
                          'scored':sum(a['pattern'].get('score') is not None for a in candidates),'symbols':[a['symbol'] for a in candidates if a['active']]},ensure_ascii=True),flush=True)
    finally:
        service.store.control(original);service.stop();runtime.executor.shutdown(wait=False)
