"""프로젝트 공개 참고 문서용 색인. 2회차 색인을 이식했다고 주장하지 않는다."""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from app.config import PROJECT_ROOT,get_settings
from app.tools.knowledge import KnowledgeService


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--directory",type=Path,default=PROJECT_ROOT/"docs"/"knowledge")
    args=parser.parse_args()
    documents=[]
    for path in sorted(args.directory.glob("*.md")):
        text=path.read_text(encoding="utf-8")
        source=next((line.removeprefix("Source: ") for line in text.splitlines() if line.startswith("Source: ")),"project reference")
        documents.append({"document":path.name,"title":text.splitlines()[0].lstrip("# "),"source":source,"text":text})
    print(json.dumps(KnowledgeService(get_settings()).index_documents(documents),ensure_ascii=False))


if __name__=="__main__": main()
