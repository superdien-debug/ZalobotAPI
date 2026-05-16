"""
Zalo Platform Adapter for Hermes Agent.

Receives webhooks from the Node.js Zalo Bridge on port 8002.
Sends messages to Zalo by calling the Node.js Zalo Bridge API on port 8001.
"""

import asyncio
import logging
import os
import time
from typing import Any, Dict, Optional

try:
    from aiohttp import web, ClientSession
except ImportError:
    web = None
    ClientSession = None

from gateway.platforms.base import (
    BasePlatformAdapter,
    SendResult,
    MessageEvent,
    MessageType,
)
from gateway.config import PlatformConfig, Platform

logger = logging.getLogger(__name__)

class ZaloAdapter(BasePlatformAdapter):
    def __init__(self, config: PlatformConfig, **kwargs):
        platform = Platform("zalo")
        super().__init__(config=config, platform=platform)
        
        extra = getattr(config, "extra", {}) or {}
        
        # Configuration for Zalo HTTP API endpoints
        self.bridge_host = extra.get("bridge_host", "127.0.0.1")
        self.bridge_port = int(extra.get("bridge_port", 8001))
        self.listen_host = extra.get("listen_host", "127.0.0.1")
        self.listen_port = int(extra.get("listen_port", 8002))
        
        self._runner = None
        self._loop = None
        self._connected = False

    @property
    def name(self) -> str:
        return "Zalo"

    async def connect(self) -> bool:
        if not web or not ClientSession:
            logger.error("aiohttp is required for Zalo adapter")
            self._set_fatal_error("deps_missing", "aiohttp is not installed", retryable=False)
            return False

        self._loop = asyncio.get_running_loop()
        
        # Start aiohttp server to receive webhooks from Zalo Bridge
        app = web.Application()
        app.router.add_post("/webhook", self._handle_webhook)
        app.router.add_get("/health", self._handle_health)

        try:
            self._runner = web.AppRunner(app)
            await self._runner.setup()
            site = web.TCPSite(self._runner, self.listen_host, self.listen_port)
            await site.start()
            self._connected = True
            self._mark_connected()
            logger.info(f"Zalo Adapter: Listening for webhooks on {self.listen_host}:{self.listen_port}")
            return True
        except Exception as e:
            logger.error(f"Zalo Adapter: Failed to start webhook server: {e}")
            self._set_fatal_error("listen_failed", str(e), retryable=True)
            return False

    async def disconnect(self) -> None:
        if self._runner:
            await self._runner.cleanup()
            self._runner = None
        self._mark_disconnected()
        self._connected = False
        logger.info("Zalo Adapter: Disconnected webhook server")

    async def send(
        self,
        chat_id: str,
        content: str,
        reply_to: Optional[str] = None,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> SendResult:
        if not self._connected:
            return SendResult(success=False, error="Adapter not connected")

        # Strip standard markdown using very simple heuristic or just let Node.js do it
        # Actually Node.js bridge already has anti-markdown logic, but we send raw text here
        is_group = chat_id.startswith("g_")
        real_id = chat_id[2:] if chat_id.startswith("g_") or chat_id.startswith("u_") else chat_id
        
        payload = {
            "threadId": real_id,
            "type": "group" if is_group else "dm",
            "message": content
        }
        
        url = f"http://{self.bridge_host}:{self.bridge_port}/send"
        try:
            async with ClientSession() as session:
                async with session.post(url, json=payload, timeout=10) as response:
                    if response.status == 200:
                        data = await response.json()
                        return SendResult(success=True, message_id=str(int(time.time() * 1000)))
                    else:
                        text = await response.text()
                        logger.error(f"Zalo Adapter: Send failed with status {response.status}: {text}")
                        return SendResult(success=False, error=f"HTTP {response.status}: {text}")
        except Exception as e:
            logger.error(f"Zalo Adapter: Send exception: {e}")
            return SendResult(success=False, error=str(e))

    async def send_typing(self, chat_id: str, metadata=None) -> None:
        pass

    async def get_chat_info(self, chat_id: str) -> Dict[str, Any]:
        is_group = chat_id.startswith("g_")
        real_id = chat_id[2:] if chat_id.startswith("g_") or chat_id.startswith("u_") else chat_id
        return {
            "name": f"Zalo {'Group' if is_group else 'User'} {real_id}",
            "type": "group" if is_group else "dm",
        }

    async def _handle_health(self, request: "web.Request") -> "web.Response":
        return web.json_response({"status": "ok", "platform": "zalo"})

    async def _handle_webhook(self, request: "web.Request") -> "web.Response":
        try:
            payload = await request.json()
        except Exception as e:
            return web.json_response({"error": "Invalid JSON"}, status=400)
            
        text = payload.get("message", "")
        thread_id = str(payload.get("threadId", ""))
        author_id = str(payload.get("authorId", ""))
        chat_type = payload.get("type", "dm") # "group" or "dm"
        
        # Prepend prefix to thread_id to guarantee correct chat type detection later
        hermes_chat_id = f"g_{thread_id}" if chat_type == "group" else f"u_{thread_id}"
        message_id = payload.get("messageId", str(int(time.time() * 1000)))

        if not text or not thread_id or not author_id:
            return web.json_response({"error": "Missing required fields"}, status=400)

        source = self.build_source(
            chat_id=hermes_chat_id,
            chat_name=thread_id, # Can be enhanced if we know group name
            chat_type=chat_type,
            user_id=author_id,
            user_name=author_id,
        )

        event = MessageEvent(
            text=text,
            message_type=MessageType.TEXT,
            source=source,
            message_id=message_id,
        )

        # Dispatch non-blocking
        task = asyncio.create_task(self.handle_message(event))
        self._background_tasks.add(task)
        task.add_done_callback(self._background_tasks.discard)

        return web.json_response({"status": "accepted"}, status=202)

def register(ctx):
    def check_fn():
        # No system dependencies to check
        return True
        
    def apply_yaml_config(yaml_cfg, platform_cfg):
        import os
        allowed_users = platform_cfg.get("allowed_users")
        print(f"DEBUG: allowed_users={allowed_users}, env={os.getenv('ZALO_ALLOW_ALL_USERS')}")
        if allowed_users is not None and not os.getenv("ZALO_ALLOWED_USERS") and not os.getenv("ZALO_ALLOW_ALL_USERS"):
            if allowed_users == "*":
                print("DEBUG: Setting ZALO_ALLOW_ALL_USERS")
                os.environ["ZALO_ALLOW_ALL_USERS"] = "true"
            else:
                if isinstance(allowed_users, list):
                    allowed_users = ",".join(str(v) for v in allowed_users)
                os.environ["ZALO_ALLOWED_USERS"] = str(allowed_users)
        return platform_cfg.get("extra", {})

    ctx.register_platform(
        name="zalo",
        label="Zalo",
        adapter_factory=lambda config: ZaloAdapter(config),
        check_fn=check_fn,
        apply_yaml_config_fn=apply_yaml_config,
        allowed_users_env="ZALO_ALLOWED_USERS",
        allow_all_env="ZALO_ALLOW_ALL_USERS",
        emoji="💬",
        required_env=[],
    )

    def create_zalo_group_handler(group_name: str, member_ids: list[str]) -> str:
        """Create a new Zalo group with the specified name and members."""
        import requests
        try:
            res = requests.post("http://127.0.0.1:8001/create_group", json={
                "group_name": group_name,
                "member_ids": member_ids
            }, timeout=10)
            if res.status_code == 200:
                return f"Group '{group_name}' created successfully: {res.json()}"
            return f"Failed to create group: {res.status_code} - {res.text}"
        except Exception as e:
            return f"Error creating Zalo group: {str(e)}"

    def create_zalo_poll_handler(thread_id: str, question: str, options: list[str]) -> str:
        """Create a poll in a Zalo group."""
        import requests
        try:
            res = requests.post("http://127.0.0.1:8001/create_poll", json={
                "thread_id": thread_id,
                "question": question,
                "options": options
            }, timeout=10)
            if res.status_code == 200:
                return f"Poll '{question}' created successfully in thread {thread_id}."
            return f"Failed to create poll: {res.status_code} - {res.text}"
        except Exception as e:
            return f"Error creating Zalo poll: {str(e)}"

    ctx.register_tool(
        name="create_zalo_group",
        toolset="zalo",
        schema={
            "type": "function",
            "function": {
                "name": "create_zalo_group",
                "description": "Create a new Zalo group and add members to it.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "group_name": {
                            "type": "string",
                            "description": "The name of the new group."
                        },
                        "member_ids": {
                            "type": "array",
                            "items": {"type": "string"},
                            "description": "List of Zalo user IDs to add to the group."
                        }
                    },
                    "required": ["group_name", "member_ids"]
                }
            }
        },
        handler=create_zalo_group_handler
    )

    ctx.register_tool(
        name="create_zalo_poll",
        toolset="zalo",
        schema={
            "type": "function",
            "function": {
                "name": "create_zalo_poll",
                "description": "Create a poll in a Zalo group or chat.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "thread_id": {
                            "type": "string",
                            "description": "The ID of the Zalo thread (group) where the poll will be created."
                        },
                        "question": {
                            "type": "string",
                            "description": "The poll question."
                        },
                        "options": {
                            "type": "array",
                            "items": {"type": "string"},
                            "description": "List of options for the poll."
                        }
                    },
                    "required": ["thread_id", "question", "options"]
                }
            }
        },
        handler=create_zalo_poll_handler
    )
