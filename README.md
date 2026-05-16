# ZaloBot API & Hermes Agent Plugin

This repository provides everything you need to connect your Zalo account to Hermes Agent as a fully functional Chatbot platform.

It consists of two main components:
1. **Zalo Bridge**: A Flask web server that wraps the unofficial Zalo API (`zlapi`) into simple HTTP endpoints. It acts as an intermediary between Zalo's websocket and the Hermes Agent.
2. **Hermes Zalo Plugin**: The platform adapter plugin for Hermes Agent.

## 1. Setting up the Zalo Bridge

The Zalo Bridge needs to be run locally or on a server, and requires your Zalo Web cookies.

### Prerequisites

```bash
cd bridge
pip install -r requirements.txt
```

### Configuration

1. Log into Zalo Web in your browser.
2. Open Developer Tools (F12) -> Application -> Cookies.
3. Extract your `cookie` string and `imei` (usually stored in Local Storage).
4. Copy `zalo_config.json.example` to `zalo_config.json` and fill in your credentials:

```json
{
  "imei": "your_imei_here",
  "cookie": "your_cookie_here"
}
```

### Running the Bridge

```bash
python3 zalo_bridge.py
```

The bridge will start on `http://127.0.0.1:8001`. It will listen for incoming messages from Zalo and forward them to the Hermes Agent at `http://127.0.0.1:3000/api/hermes/webhook/zalo`. It also provides endpoints like `/send`, `/create_group`, and `/create_poll` for the Hermes Agent to use.

---

## 2. Installing the Hermes Agent Plugin

The Hermes Plugin enables Hermes Agent to receive Zalo messages and reply to them, utilizing tools like group creation and poll creation.

### Installation

1. Go to your `hermes-agent` installation folder.
2. Copy the `hermes_plugin` directory from this repository into the `plugins/platforms/` folder and rename it to `zalo`:

```bash
cp -r hermes_plugin /path/to/hermes-agent/plugins/platforms/zalo
```

3. Restart your Hermes Gateway:
```bash
hermes gateway restart
```
*(Or if you are using Docker, restart your hermes docker container).*

### Supported Tools

This plugin registers the following capabilities in Hermes Agent:
- Responding to messages in Threads and Direct Messages.
- `create_zalo_group`: Create a Zalo group and add members automatically.
- `create_zalo_poll`: Create a poll inside a chat thread.

## Architecture

Zalo Web -> `zlapi` -> Zalo Bridge (Flask) -> HTTP Webhook -> Hermes Agent
Hermes Agent -> HTTP POST -> Zalo Bridge (Flask) -> `zlapi` -> Zalo Web
