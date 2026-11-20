import json
import time
from datetime import datetime,timezone
from uuid import uuid4
from app.storage import dump
from app.detector.models import DEFAULT_RULES


class RadarStore:
    def __init__(self,base):
        self.base=base
        with base.connection() as db:
            db.executescript("""
              CREATE TABLE IF NOT EXISTS radar_control(id INTEGER PRIMARY KEY CHECK(id=1),enabled INTEGER NOT NULL DEFAULT 0,next_due REAL NOT NULL DEFAULT 0,lease_until REAL NOT NULL DEFAULT 0,body TEXT NOT NULL DEFAULT '{}');
              INSERT OR IGNORE INTO radar_control(id) VALUES(1);
              CREATE TABLE IF NOT EXISTS radar_cache(key TEXT PRIMARY KEY,created REAL NOT NULL,body TEXT NOT NULL);
              CREATE TABLE IF NOT EXISTS radar_usage(period TEXT NOT NULL,provider TEXT NOT NULL,units INTEGER NOT NULL,PRIMARY KEY(period,provider));
              CREATE TABLE IF NOT EXISTS radar_assets(id TEXT PRIMARY KEY,body TEXT NOT NULL,updated REAL NOT NULL);
              CREATE TABLE IF NOT EXISTS radar_observations(id INTEGER PRIMARY KEY AUTOINCREMENT,asset_id TEXT NOT NULL,observed REAL NOT NULL,body TEXT NOT NULL);
              CREATE INDEX IF NOT EXISTS radar_observation_asset ON radar_observations(asset_id,observed);
              CREATE TABLE IF NOT EXISTS radar_rules(id TEXT NOT NULL,version INTEGER NOT NULL,created REAL NOT NULL,body TEXT NOT NULL,PRIMARY KEY(id,version));
              CREATE TABLE IF NOT EXISTS radar_backtests(id TEXT PRIMARY KEY,asset_id TEXT NOT NULL,rule_id TEXT NOT NULL,created REAL NOT NULL,body TEXT NOT NULL);
              CREATE TABLE IF NOT EXISTS radar_liquidations(id TEXT PRIMARY KEY,symbol TEXT NOT NULL,event_time REAL NOT NULL,body TEXT NOT NULL);
              CREATE INDEX IF NOT EXISTS radar_liquidations_symbol ON radar_liquidations(symbol,event_time);
              CREATE TABLE IF NOT EXISTS radar_chain_jobs(asset_id TEXT PRIMARY KEY,enabled INTEGER NOT NULL DEFAULT 1,next_due REAL NOT NULL DEFAULT 0,lease_until REAL NOT NULL DEFAULT 0,last_error TEXT);
              CREATE TABLE IF NOT EXISTS radar_stream_windows(id TEXT NOT NULL,symbol TEXT NOT NULL,started REAL NOT NULL,ended REAL NOT NULL,PRIMARY KEY(id,symbol));
            """)
            for rule in DEFAULT_RULES:db.execute("INSERT OR IGNORE INTO radar_rules VALUES(?,?,?,?)",(rule["id"],1,time.time(),dump(rule)))

    def control(self,enabled=None):
        with self.base.connection() as db:
            if enabled is not None:db.execute("UPDATE radar_control SET enabled=?,next_due=0 WHERE id=1",(int(enabled),))
            row=dict(db.execute("SELECT * FROM radar_control WHERE id=1").fetchone())
        return {**json.loads(row.pop("body")),**row,"enabled":bool(row["enabled"]),"collecting":row["lease_until"]>time.time()}

    def request(self):
        with self.base.connection() as db:db.execute("UPDATE radar_control SET next_due=0 WHERE id=1")

    def progress(self,message):
        value=self.control()
        body={k:v for k,v in value.items() if k not in {"id","enabled","next_due","lease_until","collecting"}}
        body["progress"]=message
        with self.base.connection() as db:db.execute("UPDATE radar_control SET body=?,lease_until=CASE WHEN lease_until>? THEN ? ELSE lease_until END WHERE id=1",(dump(body),time.time(),time.time()+600))

    def sync_chain_jobs(self,identifiers):
        with self.base.connection() as db:
            db.execute("UPDATE radar_chain_jobs SET enabled=0")
            for identifier in identifiers:db.execute("INSERT INTO radar_chain_jobs(asset_id) VALUES(?) ON CONFLICT(asset_id) DO UPDATE SET enabled=1",(identifier,))

    def claim_chain(self):
        now=time.time()
        with self.base.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            row=db.execute("SELECT asset_id FROM radar_chain_jobs WHERE enabled=1 AND next_due<=? AND lease_until<=? ORDER BY next_due,asset_id LIMIT 1",(now,now)).fetchone()
            if not row:return None
            db.execute("UPDATE radar_chain_jobs SET lease_until=? WHERE asset_id=?",(now+600,row[0]))
            return row[0]

    def finish_chain(self,identifier,interval,error=None):
        with self.base.connection() as db:db.execute("UPDATE radar_chain_jobs SET lease_until=0,next_due=?,last_error=? WHERE asset_id=?",(time.time()+interval,error,identifier))

    def chain_jobs(self):
        with self.base.connection() as db:return [dict(r) for r in db.execute("SELECT * FROM radar_chain_jobs WHERE enabled=1").fetchall()]

    def enrich(self,identifier,chains,combine):
        # Read the latest market observation inside the same write transaction.
        # A slow chain read must never overwrite a newer market snapshot.
        with self.base.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            row=db.execute("SELECT body FROM radar_observations WHERE asset_id=? ORDER BY id DESC LIMIT 1",(identifier,)).fetchone()
            if not row:return None
            value=json.loads(row[0]);value["onchain"]=chains;value=combine(value)
            db.execute("INSERT INTO radar_observations(asset_id,observed,body) VALUES(?,?,?)",(identifier,time.time(),dump(value)))
        return value

    def claim(self):
        at=time.time()
        with self.base.connection() as db:
            return db.execute("UPDATE radar_control SET lease_until=? WHERE id=1 AND enabled=1 AND next_due<=? AND lease_until<=?",(at+600,at,at)).rowcount>0

    def finish(self,body,interval):
        with self.base.connection() as db:db.execute("UPDATE radar_control SET body=?,next_due=?,lease_until=0 WHERE id=1",(dump(body),time.time()+interval))

    def cache(self,key,ttl):
        with self.base.connection() as db:row=db.execute("SELECT * FROM radar_cache WHERE key=? AND created>=?",(key,time.time()-ttl)).fetchone()
        return json.loads(row["body"]) if row else None

    def put_cache(self,key,value):
        with self.base.connection() as db:db.execute("INSERT OR REPLACE INTO radar_cache VALUES(?,?,?)",(key,time.time(),dump(value)))

    def reserve(self,provider,units,maximum,monthly=False):
        period=datetime.now(timezone.utc).strftime("%Y-%m" if monthly else "%Y-%m-%d")
        with self.base.connection() as db:
            db.execute("INSERT OR IGNORE INTO radar_usage VALUES(?,?,0)",(period,provider))
            return db.execute("UPDATE radar_usage SET units=units+? WHERE period=? AND provider=? AND units+?<=?",(units,period,provider,units,maximum)).rowcount>0

    def save_asset(self,asset):
        with self.base.connection() as db:db.execute("INSERT OR REPLACE INTO radar_assets VALUES(?,?,?)",(asset["id"],dump(asset),time.time()))

    def assets(self):
        with self.base.connection() as db:rows=db.execute("SELECT body FROM radar_assets ORDER BY updated DESC LIMIT 200").fetchall()
        return [json.loads(r["body"]) for r in rows]

    def asset(self,identifier):
        with self.base.connection() as db:row=db.execute("SELECT body FROM radar_assets WHERE id=?",(identifier,)).fetchone()
        return json.loads(row["body"]) if row else None

    def observe(self,asset_id,value):
        with self.base.connection() as db:
            db.execute("INSERT INTO radar_observations(asset_id,observed,body) VALUES(?,?,?)",(asset_id,time.time(),dump(value)))
            db.execute("DELETE FROM radar_observations WHERE observed<?",(time.time()-30*86400,))

    def latest(self,asset_id):
        with self.base.connection() as db:row=db.execute("SELECT body FROM radar_observations WHERE asset_id=? ORDER BY id DESC LIMIT 1",(asset_id,)).fetchone()
        return json.loads(row["body"]) if row else None

    def rules(self):
        with self.base.connection() as db:rows=db.execute("SELECT r.body FROM radar_rules r JOIN (SELECT id,MAX(version) v FROM radar_rules GROUP BY id) x ON r.id=x.id AND r.version=x.v ORDER BY r.created").fetchall()
        return [json.loads(row["body"]) for row in rows]

    def save_rule(self,value):
        identifier=value.get("id") or uuid4().hex
        with self.base.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            version=db.execute("SELECT COALESCE(MAX(version),0)+1 FROM radar_rules WHERE id=?",(identifier,)).fetchone()[0]
            value={**value,"id":identifier,"version":version}
            db.execute("INSERT INTO radar_rules VALUES(?,?,?,?)",(identifier,version,time.time(),dump(value)))
        return value

    def save_backtest(self,asset_id,rule_id,value):
        identifier=uuid4().hex
        with self.base.connection() as db:db.execute("INSERT INTO radar_backtests VALUES(?,?,?,?,?)",(identifier,asset_id,rule_id,time.time(),dump(value)))
        return {**value,"id":identifier}

    def backtests(self):
        with self.base.connection() as db:rows=db.execute("SELECT id,asset_id,rule_id,created,body FROM radar_backtests ORDER BY created DESC LIMIT 20").fetchall()
        return [{"id":r["id"],"asset_id":r["asset_id"],"rule_id":r["rule_id"],"created":r["created"],"summary":json.loads(r["body"]).get("summary"),
                 "rule_name":json.loads(r["body"]).get("rule",{}).get("name"),"rule_version":json.loads(r["body"]).get("rule",{}).get("version")} for r in rows]

    def backtest(self,identifier):
        with self.base.connection() as db:row=db.execute("SELECT id,body FROM radar_backtests WHERE id=?",(identifier,)).fetchone()
        return {**json.loads(row["body"]),"id":row["id"]} if row else None

    def liquidation(self,event):
        with self.base.connection() as db:
            added=db.execute("INSERT OR IGNORE INTO radar_liquidations VALUES(?,?,?,?)",(event["id"],event["symbol"],event["time"],dump(event))).rowcount>0
            db.execute("DELETE FROM radar_liquidations WHERE event_time<?",(time.time()-7*86400,))
        return added

    def touch_stream(self,identifier,symbols,started,ended):
        if ended<started:return
        with self.base.connection() as db:
            db.executemany("INSERT INTO radar_stream_windows VALUES(?,?,?,?) ON CONFLICT(id,symbol) DO UPDATE SET ended=MAX(ended,excluded.ended)",[(identifier,s,started,ended) for s in symbols])
            db.execute("DELETE FROM radar_stream_windows WHERE ended<?",(time.time()-7*86400,))

    def stream_covers(self,symbol,start,end):
        if not symbol or start>=end:return False
        with self.base.connection() as db:rows=db.execute("SELECT started,ended FROM radar_stream_windows WHERE symbol=? AND ended>=? AND started<=? ORDER BY started",(symbol,start,end)).fetchall()
        cursor=start
        for row in rows:
            if row["started"]>cursor:return False
            cursor=max(cursor,row["ended"])
            if cursor>=end:return True
        return False

    def liquidations(self,symbol,start):
        with self.base.connection() as db:rows=db.execute("SELECT body FROM radar_liquidations WHERE symbol=? AND event_time>=? ORDER BY event_time",(symbol,start)).fetchall()
        return [json.loads(r["body"]) for r in rows]
