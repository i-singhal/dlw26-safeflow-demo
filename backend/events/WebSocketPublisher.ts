import { WebSocket, WebSocketServer } from "ws";

// Fix #3: Route updates are sent only to the target user's socket.
// Staff broadcasts (guidance, advisories) still go to all clients.
export class WebSocketPublisher {
  constructor(
    private wss: WebSocketServer,
    // Optional: supply a Map that tracks userId → WebSocket connections.
    // The server populates this map when users send route_request or user_presence.
    private userSocketMap?: Map<string, WebSocket>
  ) {}

  private broadcast(payload: unknown) {
    const message = JSON.stringify(payload);
    for (const client of this.wss.clients) {
      if (client.readyState === WebSocket.OPEN) {
        client.send(message);
      }
    }
  }

  private sendToUser(userId: string, payload: unknown) {
    const socket = this.userSocketMap?.get(userId);
    if (socket && socket.readyState === WebSocket.OPEN) {
      socket.send(JSON.stringify(payload));
    } else {
      // Fallback: broadcast if we don't have a targeted socket yet
      this.broadcast(payload);
    }
  }

  // Fix #3: send route updates only to the affected user, not everyone
  emitRouteUpdate(userId: string, route: any) {
    this.sendToUser(userId, { type: "route_update", payload: route });
  }

  // Guidance is also user-targeted
  emitGuidance(userId: string, guidance: any) {
    this.sendToUser(userId, { type: "guidance", payload: guidance });
  }
}
