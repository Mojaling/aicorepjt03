import hashlib
import json
import time
from threading import Event,Lock,Thread
from uuid import uuid4
from app.detector.providers import numeric


def decode_liquidations(message):
    topic=message.get("topic","")
    if not topic.startswith("allLiquidation."):return []
    symbol=topic.split(".",1)[1];events=[];occurrences={}
    for row in message.get("data",[]):
        if row.get("s")!=symbol or row.get("S") not in ("Buy","Sell"):raise ValueError("liquidation identity")
        size,price=numeric(row["v"]),numeric(row["p"]);timestamp=int(row["T"])/1000
        if size<=0 or price<=0 or not 0<=time.time()-timestamp<300:raise ValueError("liquidation bounds")
        canonical=json.dumps(row,sort_keys=True);index=occurrences.get(canonical,0);occurrences[canonical]=index+1
        key=f"{topic}:{message.get('ts','')}:{canonical}:{index}"
        events.append({"id":hashlib.sha256(key.encode()).hexdigest(),"symbol":symbol,"time":timestamp,"side":"long" if row["S"]=="Buy" else "short",
                       "size":size,"bankruptcy_price":price,"notional":size*price,"unit":"USDT","source":"Bybit allLiquidation",
                       "identity_scope":"수신 배치 시각·내용·동일 행 발생순서 기준 중복 제거. 제공자 고유 청산 ID는 없습니다."})
    return events


class LiquidationStream:
    def __init__(self,store):
        self.store=store;self.symbols=[];self.thread=None;self.stopped=Event();self.lock=Lock();self.connection=None
        self.since=None;self.connected=False;self.error=None;self.received=0

    def configure(self,symbols):
        symbols=sorted(set(symbols))
        if symbols==self.symbols and self.thread and self.thread.is_alive() and not self.stopped.is_set():return
        self.stop()
        if self.thread and self.thread.is_alive():
            self.error="이전 스트림 종료를 기다립니다. 다음 주기에 연결합니다.";return
        self.symbols=symbols
        if not symbols:return
        self.stopped=Event()
        self.thread=Thread(target=self._loop,args=(symbols,self.stopped),name="bybit-liquidations",daemon=True)
        self.thread.start()

    def stop(self):
        self.stopped.set()
        with self.lock:connection=self.connection
        if connection:
            try:connection.close(timeout=.5)
            except Exception:pass
        if self.thread:self.thread.join(timeout=5)
        self.connected=False;self.since=None

    def status(self):
        return {"connected":self.connected,"since":self.since,"symbols":self.symbols,"received_events":self.received,"error":self.error,
                "scope":"연결 이후 Bybit 해당 선물의 수신 이벤트만 포함. 과거·단절 구간·타 거래소 청산은 확인 불가. 명목액은 파산가격×수량입니다."}

    def window(self,symbol,start,end):
        if not self.store.stream_covers(symbol,start,end):return None
        return [e for e in self.store.liquidations(symbol,start) if e["time"]<end]

    def _loop(self,symbols,stopped):
        import websocket
        while not stopped.is_set():
            connection=None;identifier=uuid4().hex;since=None
            try:
                connection=websocket.create_connection("wss://stream.bybit.com/v5/public/linear",timeout=3)
                with self.lock:self.connection=connection
                connection.settimeout(1)
                connection.send(json.dumps({"op":"subscribe","args":["allLiquidation."+s for s in symbols]}))
                last_ping=time.monotonic();last_message=time.monotonic()
                while not stopped.is_set():
                    if time.monotonic()-last_ping>=20:connection.send('{"op":"ping"}');last_ping=time.monotonic()
                    try:message=json.loads(connection.recv())
                    except websocket.WebSocketTimeoutException:
                        if time.monotonic()-last_message>45:raise ValueError("heartbeat timeout")
                        continue
                    last_message=time.monotonic()
                    if message.get("op")=="subscribe":
                        if not message.get("success"):raise ValueError("subscription failed")
                        self.connected=True;since=self.since=time.time();self.error=None
                    for event in decode_liquidations(message):
                        if event["symbol"] in symbols:self.received+=self.store.liquidation(event)
                    if since is not None:self.store.touch_stream(identifier,symbols,since,time.time())
            except Exception:
                if not stopped.is_set():self.error="공개 청산 스트림 단절 또는 응답 오류. 자동 재연결 대기."
            finally:
                self.connected=False;self.since=None
                with self.lock:self.connection=None
                if connection:
                    try:connection.close(timeout=.5)
                    except Exception:pass
            stopped.wait(5)
