import argparse
import json
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from app.runtime import Runtime
from app.config import get_settings
from app.detector.patterns import PatternService


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--refresh',action='store_true');args=parser.parse_args()
    runtime=Runtime(get_settings());service=PatternService(runtime.settings,runtime.store,runtime.detector.providers,runtime.detector.store)
    progress=service.store.progress;service.store.progress=lambda value:(progress(value),print(value,flush=True))
    service.store.request()
    if not service.store.claim():raise SystemExit('Case library build already leased')
    try:
        version=service.build(refresh=args.refresh)
        Path('docs/validation/pattern-evaluation.json').write_text(json.dumps(version,ensure_ascii=False,indent=2),encoding='utf-8')
        print(json.dumps({'library':version['summary'],'holdout':version['evaluation']['summary']},ensure_ascii=True),flush=True)
    except Exception:
        service.store.finish({'error':'EVALUATION_FAILED','progress':'평가를 완료하지 못했습니다. 기존 버전을 보존합니다.'},300)
        raise
    finally:runtime.executor.shutdown(wait=False)
