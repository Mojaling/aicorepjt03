import hashlib
import json
import time
from threading import Event,Lock,Thread

from app.detector.providers import numeric


def decode_liquidations(message):
    topic=message.get("topic","")
    if not topic.startswith("allLiquidation."):return []
    symbol=topic.split(".",1)[1];events=[]
    for row in message.get("data",[]):
        if row.get("s")!=symbol or row.get("S") not in ("Buy","Sell"):raise ValueError("liquidation identity")
        size,price=numeric(row["v"]),numeric(row["p"])
        timestamp=int(row["T"])/1000
        if size<=0 or price<=0 or not 0<=time.time()-timestamp<300:raise ValueError("liquidation bounds")
        # Bybit's S describes the position: Buy=long liquidated, Sell=short.
        key=json.dumps(row,sort_keys=True)+topic
        events.append({"id":hashlib.sha256(key.encode()).hexdigest(),"symbol":symbol,"time":timestamp,"side":"long" if row["S"]=="Buy" else "short",
                       "size":size,"bankruptcy_price":price,"notional":size*price,"unit":"USDT","source":"Bybit allLiquidation"})
    return events


class LiquidationStream:
    def __init__(self,store):
        self.store=store;self.symbols=[];self.thread=None;self.stopped=Event();self.lock=Lock()
        self.since=None;self.connected=False;self.error=None;self.received=0

    def configure(self,symbols):
        symbols=sorted(set(symbols))
        if symbols==self.symbols and self.thread and self.thread.is_alive():return
        self.stop();self.symbols=symbols
        if not symbols:return
        self.stopped.clear();self.thread=Thread(target=self._loop,name="bybit-liquidations",daemon=True);self.thread.start()

    def stop(self):
        self.stopped.set()
        if self.thread:self.thread.join(timeout=8)
        self.connected=False;self.since=None

    def status(self):
        return {"connected":self.connected,"since":self.since,"symbols":self.symbols,"received_events":self.received,"error":self.error,
                "scope":"연결 이후 Bybit 해당 선물에서 수신한 청산만 포함. 연결 전·단절 구간·타 거래소 청산은 확인 불가. 명목액은 파산가격×수량입니다."}

    def _loop(self):
        import websocket
        while not self.stopped.is_set():
            connection=None
            try:
                connection=websocket.create_connection("wss://stream.bybit.com/v5/public/linear",timeout=3)
                connection.settimeout(1)
                connection.send(json.dumps({"op":"subscribe","args":["allLiquidation."+s for s in self.symbols]}))
                last_ping=time.monotonic();last_message=time.monotonic()
                while not self.stopped.is_set():
                    if time.monotonic()-last_ping>=20:connection.send('{"op":"ping"}');last_ping=time.monotonic()
                    try:message=json.loads(connection.recv())
                    except websocket.WebSocketTimeoutException:
                        if time.monotonic()-last_message>45:raise ValueError("heartbeat timeout")
                        continue
                    last_message=time.monotonic()
                    if message.get("op")=="subscribe":
                        if not message.get("success"):raise ValueError("subscription failed")
                        self.connected=True;self.since=time.time();self.error=None
                    for event in decode_liquidations(message):self.store.liquidation(event);self.received+=1
            except Exception:
                self.error="공개 청산 스트림 연결 단절 또는 응답 오류. 자동 재연결 대기."
            finally:
                self.connected=False;self.since=None
                if connection:
                    try:connection.close()
                    except Exception:pass
            self.stopped.wait(5)
