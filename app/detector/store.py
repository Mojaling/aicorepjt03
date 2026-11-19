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
        with self.base.connection() as db:db.execute("UPDATE radar_control SET body=? WHERE id=1",(dump(body),))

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
        return [{"id":r["id"],"asset_id":r["asset_id"],"rule_id":r["rule_id"],"created":r["created"],"summary":json.loads(r["body"]).get("summary")} for r in rows]

    def liquidation(self,event):
        with self.base.connection() as db:
            db.execute("INSERT OR IGNORE INTO radar_liquidations VALUES(?,?,?,?)",(event["id"],event["symbol"],event["time"],dump(event)))
            db.execute("DELETE FROM radar_liquidations WHERE event_time<?",(time.time()-7*86400,))

    def liquidations(self,symbol,start):
        with self.base.connection() as db:rows=db.execute("SELECT body FROM radar_liquidations WHERE symbol=? AND event_time>=? ORDER BY event_time",(symbol,start)).fetchall()
        return [json.loads(r["body"]) for r in rows]
