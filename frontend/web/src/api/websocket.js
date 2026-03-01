function normalizeBaseUrl(url) {
  return (url || '').replace(/\/+$/, '');
}

function getWsBaseUrl() {
  return normalizeBaseUrl(process.env.REACT_APP_WS_BASE_URL || 'ws://localhost:8080');
}

export class WebSocketClient {
  constructor() {
    this.ws = null;
    this.eventHandlers = {};
    this.pendingMessages = [];
  }

  connect() {
    if (this.ws && (this.ws.readyState === WebSocket.OPEN || this.ws.readyState === WebSocket.CONNECTING)) {
      return;
    }

    this.ws = new WebSocket(getWsBaseUrl());

    this.ws.onopen = () => {
      this._reconnectAttempts = 0;
      this.emit('connect');
      for (const msg of this.pendingMessages) {
        this.ws.send(JSON.stringify(msg));
      }
      this.pendingMessages = [];
    };

    this.ws.onmessage = (event) => {
      try {
        const data = JSON.parse(event.data);
        if (data && data.type) {
          this.emit(data.type, data);
        }
      } catch {
        // Ignore malformed payloads.
      }
    };

    this.ws.onclose = () => {
      this.emit('disconnect');
      // Fix #10: reconnect with exponential backoff so the staff
      // dashboard survives a backend restart during the demo
      if (!this._destroyed) {
        const delay = Math.min(1000 * Math.pow(2, this._reconnectAttempts || 0), 15000);
        this._reconnectAttempts = (this._reconnectAttempts || 0) + 1;
        setTimeout(() => { if (!this._destroyed) this.connect(); }, delay);
      }
    };
  }

  disconnect() {
    this._destroyed = true;
    if (this.ws) {
      this.ws.close();
      this.ws = null;
    }
  }

  on(type, handler) {
    if (!this.eventHandlers[type]) {
      this.eventHandlers[type] = [];
    }
    this.eventHandlers[type].push(handler);
  }

  emit(type, event) {
    const handlers = this.eventHandlers[type] || [];
    handlers.forEach((handler) => handler(event));
  }

  send(event) {
    if (this.ws && this.ws.readyState === WebSocket.OPEN) {
      this.ws.send(JSON.stringify(event));
      return;
    }
    this.pendingMessages.push(event);
  }
}
