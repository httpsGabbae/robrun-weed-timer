from datetime import datetime, timezone
from typing import Any

from fastapi import WebSocket


class LiveWebsocketEventHub:
    def __init__(self) -> None:
        self._active_connections: set[WebSocket] = set()

    async def connect(self, websocket: WebSocket) -> None:
        await websocket.accept()
        self._active_connections.add(websocket)

    def disconnect(self, websocket: WebSocket) -> None:
        self._active_connections.discard(websocket)

    @property
    def connection_count(self) -> int:
        return len(self._active_connections)

    async def send_heartbeat_ping(self, websocket: WebSocket) -> bool:
        try:
            await websocket.send_json(
                {
                    "event_type": "ping",
                    "timestamp": datetime.now(timezone.utc).isoformat(),
                    "payload": {"status": "heartbeat"},
                }
            )
            return True
        except Exception:
            self._active_connections.discard(websocket)
            return False

    async def broadcast_event(self, event_type: str, payload: dict[str, Any]) -> None:
        if not self._active_connections:
            return

        message = {
            "event_type": event_type,
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "payload": payload,
        }

        disconnected_clients: list[WebSocket] = []
        for websocket in list(self._active_connections):
            try:
                await websocket.send_json(message)
            except Exception:
                disconnected_clients.append(websocket)

        for stale_client in disconnected_clients:
            self._active_connections.discard(stale_client)


live_event_hub = LiveWebsocketEventHub()
