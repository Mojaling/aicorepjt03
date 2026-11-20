"""Build the course submission from Git source files without secrets or runtime data."""
import argparse
import gzip
import hashlib
import io
import json
import subprocess
import zipfile
from pathlib import Path

from dotenv import dotenv_values

ROOT=Path(__file__).resolve().parents[1]
ARCHIVE='AI 코어프로젝트3_ONCHAIN ANALYST_광주_4반_이원희.zip'
CHECKLIST='docs/validation/self-check/셀프체크리스트_결과.xlsx'
REQUIRED=['README.md','docs/REQUIREMENTS.md','docs/AGENT_DESIGN.md','docs/TOOLS.md','docs/API.md',
          'docs/VERIFICATION.md',CHECKLIST,'app/main.py','app/agent/graph.py','app/tools/registry.py',
          'frontend/index.html','frontend/legacy.html','docs/validation/self-check/SELF_CHECK_RESULT.md']


def git(*args):return subprocess.check_output(['git',*args],cwd=ROOT)


def forbidden(name):
    path=Path(name);leaf=path.name.lower()
    return (any(p.lower() in {'.git','.venv','venv','data','tmp','node_modules','__pycache__'} for p in path.parts)
            or (leaf.startswith('.env') and leaf!='.env.example')
            or leaf in {'credentials.json','token.json'}
            or (leaf.endswith('.json') and leaf.startswith(('credentials','client_secret','google-client','google-token')))
            or leaf.endswith(('.db','.sqlite','.sqlite3','.pyc','.log')))


def secret_scan(raw,name,secrets):
    payloads=[raw]
    if name.endswith('.gz'):payloads.append(gzip.decompress(raw))
    if name.endswith(('.xlsx','.docx','.pptx')):
        with zipfile.ZipFile(io.BytesIO(raw)) as archive:
            payloads.extend(archive.read(p) for p in archive.namelist() if not p.endswith('/'))
    if any(secret in payload for secret in secrets for payload in payloads):
        raise ValueError('Configured credential detected in '+name)


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--check-only',action='store_true')
    parser.add_argument('--checklist-source',type=Path);args=parser.parse_args()
    names=sorted(set(p for p in git('ls-files','--cached','--others','--exclude-standard','-z').decode().split('\0') if p))
    # Archives and their sidecar hashes are attachments, never archive inputs.
    names=[p for p in names if not p.lower().endswith(('.zip','.zip.sha256')) and (ROOT/p).is_file()]
    for name in names:
        if forbidden(name):raise ValueError('Forbidden source/submission file: '+name)
    missing=[p for p in REQUIRED if p not in names]
    if missing:raise ValueError('Required deliverable missing: '+', '.join(missing))
    values=dotenv_values(ROOT/'.env')
    secrets=[str(v).encode() for k,v in values.items() if v and len(str(v))>=12
             and k.endswith(('API_KEY','ACCESS_TOKEN','CLIENT_SECRET','PASSWORD','PRIVATE_KEY'))]
    manifest={}
    for name in names:
        raw=(ROOT/name).read_bytes();secret_scan(raw,name,secrets)
        manifest[name]={'sha256':hashlib.sha256(raw).hexdigest(),'bytes':len(raw)}
    if args.checklist_source:
        if hashlib.sha256(args.checklist_source.read_bytes()).hexdigest()!=manifest[CHECKLIST]['sha256']:
            raise ValueError('Supplied checklist and submission copy differ')
    report={'project':'ONCHAIN ANALYST','archive':ARCHIVE,'source_commit':git('rev-parse','HEAD').decode().strip(),
            'required_deliverables_present':True,'payload_files':len(names),'configured_credential_types_checked':len(secrets),
            'credential_matches':0,'forbidden_paths':0,'checklist_sha256':manifest[CHECKLIST]['sha256']}
    if args.check_only:print(json.dumps(report,ensure_ascii=False));return
    dirty=[p for p in git('diff','HEAD','--name-only','-z').decode().split('\0') if p in manifest]
    untracked=[p for p in git('ls-files','--others','--exclude-standard','-z').decode().split('\0') if p in manifest]
    if dirty or untracked:raise ValueError('Commit source/deliverable changes before packaging: '+', '.join(dirty+untracked))
    destination=ROOT/ARCHIVE
    with zipfile.ZipFile(destination,'w',zipfile.ZIP_DEFLATED,compresslevel=9) as archive:
        for name in names:archive.write(ROOT/name,name)
        archive.writestr('BUILD_INFO.json',json.dumps({**report,'files':manifest},ensure_ascii=False,indent=2))
    with zipfile.ZipFile(destination) as archive:
        if archive.testzip() is not None:raise ValueError('Archive CRC check failed')
        if any(forbidden(n) for n in archive.namelist()):raise ValueError('Forbidden archive member')
        if archive.read(CHECKLIST)!=(ROOT/CHECKLIST).read_bytes():raise ValueError('Checklist changed in archive')
    digest=hashlib.sha256(destination.read_bytes()).hexdigest()
    destination.with_suffix('.zip.sha256').write_text(digest+'\n',encoding='ascii')
    print(json.dumps({**report,'archive_bytes':destination.stat().st_size,'archive_sha256':digest,'crc_check':'passed'},ensure_ascii=False))


if __name__=='__main__':main()
