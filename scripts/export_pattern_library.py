"""Ship reproducible PUBLIC market data, never a runtime database or credentials."""
import gzip
import hashlib
import json
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from app.config import get_settings
from app.runtime import Runtime

if __name__=='__main__':
    runtime=Runtime(get_settings())
    try:
        store=runtime.detector.patterns.store;version=store.latest()
        if not version:raise SystemExit('Evaluate a library first')
        body={'format':'public-market-pattern-library-v1','version':version,'cases':store.cases(include_frames=True),'tapes':store.tapes()}
        destination=Path('references/pattern-library-v1.json.gz');destination.parent.mkdir(exist_ok=True)
        raw=json.dumps(body,ensure_ascii=False,separators=(',',':'),allow_nan=False).encode()
        destination.write_bytes(gzip.compress(raw,compresslevel=9,mtime=0))
        digest=hashlib.sha256(destination.read_bytes()).hexdigest();destination.with_suffix('.gz.sha256').write_text(digest+'\n',encoding='ascii')
        print(json.dumps({'file':str(destination),'bytes':destination.stat().st_size,'uncompressed_bytes':len(raw),'sha256':digest,'summary':version['summary']},ensure_ascii=True))
    finally:runtime.executor.shutdown(wait=False)
