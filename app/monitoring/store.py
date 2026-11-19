import json
import time
from datetime import datetime,timezone
from uuid import uuid4

from app.storage import dump


class MonitorStore:
    def __init__(self,store):
        self.base=store
        with store.connection() as db:
            db.executescript("""
              CREATE TABLE IF NOT EXISTS monitors (
                id TEXT PRIMARY KEY,token_address TEXT UNIQUE NOT NULL,enabled INTEGER NOT NULL DEFAULT 1,
                created_at TEXT NOT NULL,next_due REAL NOT NULL,lease_until REAL NOT NULL DEFAULT 0,
                state TEXT NOT NULL DEFAULT '{}',last_error TEXT);
              CREATE TABLE IF NOT EXISTS monitor_samples (
                id INTEGER PRIMARY KEY AUTOINCREMENT,monitor_id TEXT NOT NULL,observed_ts REAL NOT NULL,body TEXT NOT NULL,
                FOREIGN KEY(monitor_id) REFERENCES monitors(id) ON DELETE CASCADE);
              CREATE INDEX IF NOT EXISTS monitor_samples_time ON monitor_samples(monitor_id,observed_ts);
              CREATE TABLE IF NOT EXISTS monitor_ranges (
                monitor_id TEXT NOT NULL,start_block INTEGER NOT NULL,end_block INTEGER NOT NULL,done INTEGER NOT NULL DEFAULT 0,
                error TEXT,PRIMARY KEY(monitor_id,start_block,end_block),
                FOREIGN KEY(monitor_id) REFERENCES monitors(id) ON DELETE CASCADE);
              CREATE TABLE IF NOT EXISTS monitor_transfers (
                monitor_id TEXT NOT NULL,event_id TEXT NOT NULL,block_number INTEGER NOT NULL,body TEXT NOT NULL,
                PRIMARY KEY(monitor_id,event_id),FOREIGN KEY(monitor_id) REFERENCES monitors(id) ON DELETE CASCADE);
              CREATE INDEX IF NOT EXISTS monitor_transfers_blocks ON monitor_transfers(monitor_id,block_number);
              CREATE TABLE IF NOT EXISTS monitor_usage (
                day TEXT NOT NULL,provider TEXT NOT NULL,units INTEGER NOT NULL,PRIMARY KEY(day,provider));
              CREATE TABLE IF NOT EXISTS monitor_discovery (
                id INTEGER PRIMARY KEY CHECK(id=1),enabled INTEGER NOT NULL DEFAULT 0,next_due REAL NOT NULL DEFAULT 0,body TEXT NOT NULL DEFAULT '{}');
              INSERT OR IGNORE INTO monitor_discovery(id) VALUES (1);
            """)

    def add(self,address,maximum):
        now=datetime.now(timezone.utc).isoformat()
        with self.base.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            existing=db.execute("SELECT id,enabled FROM monitors WHERE token_address=?",(address,)).fetchone()
            if (not existing or not existing["enabled"]) and db.execute("SELECT COUNT(*) FROM monitors WHERE enabled=1").fetchone()[0]>=maximum:
                raise ValueError("무료 호출 예산을 위한 동시 관찰 토큰 상한에 도달했습니다.")
            identifier=existing["id"] if existing else uuid4().hex
            if existing:
                if not existing["enabled"]:db.execute("UPDATE monitors SET enabled=1,next_due=0 WHERE id=?",(identifier,))
            else:db.execute("INSERT INTO monitors(id,token_address,created_at,next_due) VALUES (?,?,?,?)",(identifier,address,now,0))
        return self.get(identifier)

    def get(self,identifier):
        with self.base.connection() as db:
            row=db.execute("SELECT * FROM monitors WHERE id=?",(identifier,)).fetchone()
            sample=db.execute("SELECT body FROM monitor_samples WHERE monitor_id=? ORDER BY id DESC LIMIT 1",(identifier,)).fetchone()
        if not row:return None
        value=dict(row)
        value["enabled"]=bool(value["enabled"])
        value["collecting"]=value.pop("lease_until")>time.time()
        value["state"]=json.loads(value["state"])
        value["latest"]=json.loads(sample["body"]) if sample else None
        return value

    def list(self):
        with self.base.connection() as db:rows=db.execute("SELECT id FROM monitors ORDER BY created_at DESC").fetchall()
        return [self.get(row["id"]) for row in rows]

    def discovery(self,enabled=None):
        with self.base.connection() as db:
            if enabled is not None:db.execute("UPDATE monitor_discovery SET enabled=?,next_due=0 WHERE id=1",(int(enabled),))
            row=dict(db.execute("SELECT * FROM monitor_discovery WHERE id=1").fetchone())
        return {**json.loads(row["body"]),"enabled":bool(row["enabled"]),"next_due":row["next_due"],
                "scope":"DEX Screener 최신·수정 프로필의 Ethereum 주소 · 피드 제공 순서 · 남은 관찰 슬롯만 등록",
                "limitations":"유료 프로필 등 목록 편향이 있으며 전체 네트워크 탐색·위험도 순위가 아닙니다. 등록된 대상은 자동 교체하지 않습니다."}

    def claim_discovery(self,now):
        with self.base.connection() as db:
            return db.execute("UPDATE monitor_discovery SET next_due=? WHERE id=1 AND enabled=1 AND next_due<=?",(now+900,now)).rowcount>0

    def finish_discovery(self,body):
        with self.base.connection() as db:db.execute("UPDATE monitor_discovery SET body=? WHERE id=1",(dump(body),))

    def request(self,identifier):
        with self.base.connection() as db:
            return db.execute("UPDATE monitors SET next_due=0 WHERE id=?",(identifier,)).rowcount>0

    def enable(self,identifier,enabled,maximum):
        with self.base.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            if enabled and db.execute("SELECT COUNT(*) FROM monitors WHERE enabled=1 AND id<>?",(identifier,)).fetchone()[0]>=maximum:
                raise ValueError("동시 관찰 토큰 상한에 도달했습니다.")
            db.execute("UPDATE monitors SET enabled=?,next_due=0 WHERE id=?",(int(enabled),identifier))

    def claim(self,now,lease_seconds=600):
        with self.base.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            row=db.execute("SELECT id FROM monitors WHERE enabled=1 AND next_due<=? AND lease_until<=? ORDER BY next_due,created_at LIMIT 1",(now,now)).fetchone()
            if not row:return None
            db.execute("UPDATE monitors SET lease_until=? WHERE id=?",(now+lease_seconds,row["id"]))
        return self.get(row["id"])

    def finish(self,identifier,state,interval,error=None):
        with self.base.connection() as db:
            db.execute("UPDATE monitors SET state=?,last_error=?,next_due=?,lease_until=0 WHERE id=?",(dump(state),error,time.time()+interval,identifier))

    def sample(self,identifier,body,at):
        with self.base.connection() as db:
            db.execute("INSERT INTO monitor_samples(monitor_id,observed_ts,body) VALUES (?,?,?)",(identifier,at.timestamp(),dump(body)))

    def history(self,identifier,limit=200):
        with self.base.connection() as db:
            rows=db.execute("SELECT body FROM monitor_samples WHERE monitor_id=? ORDER BY id DESC LIMIT ?",(identifier,limit)).fetchall()
        return [json.loads(row["body"]) for row in reversed(rows)]

    def before(self,identifier,cutoff,tolerance):
        with self.base.connection() as db:
            row=db.execute("SELECT body FROM monitor_samples WHERE monitor_id=? AND observed_ts<=? AND observed_ts>=? ORDER BY observed_ts DESC LIMIT 1",
                           (identifier,cutoff.timestamp(),cutoff.timestamp()-tolerance)).fetchone()
        return json.loads(row["body"]) if row else None

    def reserve(self,provider,units,maximum):
        day=datetime.now(timezone.utc).date().isoformat()
        with self.base.connection() as db:
            db.execute("INSERT OR IGNORE INTO monitor_usage VALUES (?,?,0)",(day,provider))
            updated=db.execute("UPDATE monitor_usage SET units=units+? WHERE day=? AND provider=? AND units+?<=?",(units,day,provider,units,maximum)).rowcount
        return updated>0

    def add_ranges(self,identifier,start,end,span=512):
        if start>end:return
        with self.base.connection() as db:
            rows=db.execute("SELECT start_block,end_block FROM monitor_ranges WHERE monitor_id=? AND end_block>=? AND start_block<=? ORDER BY start_block",(identifier,start,end)).fetchall()
            gaps=[]
            cursor=start
            for row in rows:
                if row["start_block"]>cursor:gaps.append((cursor,min(end,row["start_block"]-1)))
                cursor=max(cursor,row["end_block"]+1)
            if cursor<=end:gaps.append((cursor,end))
            for low,high in gaps:
                for part in range(low,high+1,span):
                    db.execute("INSERT OR IGNORE INTO monitor_ranges(monitor_id,start_block,end_block) VALUES (?,?,?)",(identifier,part,min(part+span-1,high)))

    def pending(self,identifier,cutoff):
        with self.base.connection() as db:
            row=db.execute("SELECT * FROM monitor_ranges WHERE monitor_id=? AND done=0 AND end_block>=? ORDER BY end_block DESC LIMIT 1",(identifier,cutoff)).fetchone()
        return dict(row) if row else None

    def split(self,job):
        mid=(job["start_block"]+job["end_block"])//2
        with self.base.connection() as db:
            db.execute("DELETE FROM monitor_ranges WHERE monitor_id=? AND start_block=? AND end_block=?",(job["monitor_id"],job["start_block"],job["end_block"]))
            for low,high in ((job["start_block"],mid),(mid+1,job["end_block"])):
                db.execute("INSERT OR IGNORE INTO monitor_ranges(monitor_id,start_block,end_block) VALUES (?,?,?)",(job["monitor_id"],low,high))

    def reset_ranges(self,identifier):
        with self.base.connection() as db:db.execute("DELETE FROM monitor_ranges WHERE monitor_id=?",(identifier,))

    def reset_chain_cache(self,identifier):
        # 재조직된 체인의 이벤트를 새 체인의 완료 범위와 섞지 않는다. 비교 샘플은 보존한다.
        with self.base.connection() as db:
            db.execute("DELETE FROM monitor_ranges WHERE monitor_id=?",(identifier,))
            db.execute("DELETE FROM monitor_transfers WHERE monitor_id=?",(identifier,))

    def complete(self,job,events):
        with self.base.connection() as db:
            db.executemany("INSERT OR IGNORE INTO monitor_transfers VALUES (?,?,?,?)",[(job["monitor_id"],event["event_id"],event["block_number"],dump(event)) for event in events])
            db.execute("UPDATE monitor_ranges SET done=1,error=NULL WHERE monitor_id=? AND start_block=? AND end_block=?",(job["monitor_id"],job["start_block"],job["end_block"]))

    def coverage(self,identifier,start,end):
        with self.base.connection() as db:
            rows=db.execute("SELECT start_block,end_block FROM monitor_ranges WHERE monitor_id=? AND done=1 AND end_block>=? AND start_block<=? ORDER BY start_block",(identifier,start,end)).fetchall()
        cursor=start
        covered=0
        for row in rows:
            low,high=max(start,row["start_block"]),min(end,row["end_block"])
            if high>=max(cursor,low):covered+=high-max(cursor,low)+1
            cursor=max(cursor,high+1)
        total=max(0,end-start+1)
        return {"start_block":start,"end_block":end,"covered_blocks":covered,"total_blocks":total,"complete":total>0 and covered==total,
                "queried_block_percent":round(covered/total*100,2) if total else None}

    def transfers(self,identifier,start,end):
        with self.base.connection() as db:
            rows=db.execute("SELECT body FROM monitor_transfers WHERE monitor_id=? AND block_number BETWEEN ? AND ? ORDER BY block_number,event_id",(identifier,start,end)).fetchall()
        return [json.loads(row["body"]) for row in rows]

    def prune(self,identifier,min_block,now):
        with self.base.connection() as db:
            db.execute("DELETE FROM monitor_transfers WHERE monitor_id=? AND block_number<?",(identifier,min_block))
            db.execute("DELETE FROM monitor_ranges WHERE monitor_id=? AND end_block<?",(identifier,min_block))
            db.execute("DELETE FROM monitor_samples WHERE monitor_id=? AND observed_ts<?",(identifier,now.timestamp()-30*86400))
