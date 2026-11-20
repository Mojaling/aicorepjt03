"""Fetch public historical data. Does not label tokens criminal or execute orders."""
import json
import argparse
import sys
import time
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from app.runtime import Runtime
from app.config import get_settings
from app.detector.corpus import PatternStore,research_universe,collect_tape
from app.detector.providers import SourceError


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--days',type=int,default=180);args=parser.parse_args()
    runtime=Runtime(get_settings());store=PatternStore(runtime.store);results=[]
    try:
        assets=research_universe(runtime.detector.providers,runtime.detector.store)
        print(json.dumps({'selected_assets':[a['id'] for a in assets]}),flush=True)
        for asset in assets:
            try:
                value=store.tape(asset['id'])
                if value and value.get('requested_hours',0)<args.days*24:value=None
                if not value:value=collect_tape(runtime.detector.providers,asset,days=args.days);store.put_tape(value)
                row={'asset':asset['id'],'source':value['source'],'hours':len(value['candles']),'oi':len(value['derivatives'].get('oi',[])),'funding':len(value['derivatives'].get('funding',[])),'sha256':value['sha256']}
            except SourceError as exc:row={'asset':asset['id'],'error':exc.code}
            results.append(row);print(json.dumps(row,ensure_ascii=True),flush=True)
        Path('docs/validation/pattern-corpus.json').write_text(json.dumps({'checked_at':time.time(),'requested_days':args.days,'assets':results},ensure_ascii=False,indent=2),encoding='utf-8')
    finally:runtime.executor.shutdown(wait=False)
