"""WebSocket connection manager for real-time dashboard updates."""

import json
from typing import List
from fastapi import WebSocket


class ConnectionManager:
    """Manages active WebSocket connections and broadcasts updates."""

    def __init__(self):
        self.active_connections: List[WebSocket] = []

    async def connect(self, websocket: WebSocket) -> None:
        """Accept and register a new WebSocket connection."""
        await websocket.accept()
        self.active_connections.append(websocket)

    def disconnect(self, websocket: WebSocket) -> None:
        """Remove a WebSocket connection from the active list."""
        if websocket in self.active_connections:
            self.active_connections.remove(websocket)

    async def broadcast(self, message: str) -> None:
        """Send a text message to all connected clients."""
        disconnected = []
        for connection in self.active_connections:
            try:
                await connection.send_text(message)
            except Exception:
                disconnected.append(connection)
        for conn in disconnected:
            self.disconnect(conn)

    async def broadcast_json(self, data: dict) -> None:
        """Serialize data to JSON and broadcast to all connected clients."""
        message = json.dumps(data, default=str)
        await self.broadcast(message)


async def broadcast_dashboard_update(manager: ConnectionManager, data: dict) -> None:
    """Convenience function to broadcast a dashboard state update."""
    await manager.broadcast_json(data)
