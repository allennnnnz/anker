"""Cooperate with Anker Dock Manager's optional local serial-port relay."""
import json
import threading
import time
import websocket

class RelayLease:
    """Cooperate with ADM's local serial-port relay; never seize a busy port."""
    def __init__(self):
        self.ws = None
        self.result = None
        self.event = threading.Event()
        self.stop = threading.Event()

    def __enter__(self):
        try:
            self.ws = websocket.create_connection('ws://127.0.0.1:47291', timeout=1, suppress_origin=True)
        except (OSError, websocket.WebSocketException):
            return self
        def listen():
            while not self.stop.is_set():
                try:
                    msg = json.loads(self.ws.recv())
                except websocket.WebSocketTimeoutException:
                    continue
                except (OSError, ValueError, websocket.WebSocketException):
                    break
                kind = msg.get('type')
                if kind in ('port_busy', 'port_released'):
                    self.result = kind
                    self.event.set()
                elif kind == 'release_port':
                    try:
                        self.ws.send(json.dumps({'type': 'port_busy'}))
                    except (OSError, websocket.WebSocketException):
                        break
        self.thread = threading.Thread(target=listen, daemon=True)
        self.thread.start()
        self.ws.send(json.dumps({'type': 'release_port'}))
        self.event.wait(2)
        if self.result == 'port_busy':
            self.__exit__(None, None, None)
            raise RuntimeError('Anker App is active or transferring data. Put it in the background, then retry.')
        time.sleep(.4)
        return self

    def __exit__(self, *args):
        self.stop.set()
        if self.ws:
            try:
                self.ws.close()
            except OSError:
                pass
