import json
import socket
from pathlib import Path
from typing import Any, Dict, List, Optional, Union

import aiohttp


class TelegramAPIError(Exception):
    def __init__(self, description: str, error_code: int = 0) -> None:
        super().__init__(description)
        self.description = description
        self.error_code = error_code


class TelegramClient:
    """Lightweight async Telegram Bot API client over aiohttp."""

    def __init__(self, token: str) -> None:
        self.token = token.strip()
        self.base_url = f"https://api.telegram.org/bot{self.token}"
        self._session: Optional[aiohttp.ClientSession] = None

    async def get_session(self) -> aiohttp.ClientSession:
        if self._session is None or self._session.closed:
            connector = aiohttp.TCPConnector(family=socket.AF_INET)
            self._session = aiohttp.ClientSession(
                connector=connector,
                timeout=aiohttp.ClientTimeout(total=65, connect=10),
            )
        return self._session

    async def close(self) -> None:
        if self._session and not self._session.closed:
            await self._session.close()

    async def call(self, method: str, data: Optional[Dict[str, Any]] = None) -> Any:
        session = await self.get_session()
        async with session.post(f"{self.base_url}/{method}", json=data or {}) as resp:
            payload = await resp.json()
            if not payload.get("ok"):
                raise TelegramAPIError(
                    payload.get("description", "Telegram API error"),
                    payload.get("error_code", resp.status),
                )
            return payload.get("result")

    async def _post_multipart(self, method: str, form: aiohttp.FormData) -> Any:
        session = await self.get_session()
        async with session.post(f"{self.base_url}/{method}", data=form) as resp:
            payload = await resp.json()
            if not payload.get("ok"):
                raise TelegramAPIError(
                    payload.get("description", "Telegram API error"),
                    payload.get("error_code", resp.status),
                )
            return payload.get("result")

    async def get_me(self) -> Dict[str, Any]:
        return await self.call("getMe")

    async def set_my_commands(self, commands: List[Dict[str, str]]) -> bool:
        return await self.call("setMyCommands", {"commands": commands})

    async def get_updates(self, offset: int = 0, timeout: int = 30) -> List[Dict[str, Any]]:
        return await self.call(
            "getUpdates",
            {
                "offset": offset,
                "timeout": timeout,
                "allowed_updates": ["message", "callback_query"],
            },
        )

    async def send_message(
        self,
        chat_id: Union[int, str],
        text: str,
        reply_markup: Optional[Dict[str, Any]] = None,
        parse_mode: str = "HTML",
        disable_web_page_preview: bool = True,
        reply_to_message_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        payload: Dict[str, Any] = {
            "chat_id": chat_id,
            "text": text,
            "parse_mode": parse_mode,
            "disable_web_page_preview": disable_web_page_preview,
        }
        if reply_markup:
            payload["reply_markup"] = reply_markup
        if reply_to_message_id:
            payload["reply_to_message_id"] = reply_to_message_id
        return await self.call("sendMessage", payload)

    async def edit_message_text(
        self,
        chat_id: Union[int, str],
        message_id: int,
        text: str,
        reply_markup: Optional[Dict[str, Any]] = None,
        parse_mode: str = "HTML",
        disable_web_page_preview: bool = True,
    ) -> Any:
        payload: Dict[str, Any] = {
            "chat_id": chat_id,
            "message_id": message_id,
            "text": text,
            "parse_mode": parse_mode,
            "disable_web_page_preview": disable_web_page_preview,
        }
        if reply_markup:
            payload["reply_markup"] = reply_markup
        try:
            return await self.call("editMessageText", payload)
        except TelegramAPIError as exc:
            if "message is not modified" in exc.description.lower():
                return None
            raise

    async def delete_message(self, chat_id: Union[int, str], message_id: int) -> None:
        try:
            await self.call("deleteMessage", {"chat_id": chat_id, "message_id": message_id})
        except Exception:
            pass

    async def answer_callback_query(
        self,
        callback_query_id: str,
        text: Optional[str] = None,
        show_alert: bool = False,
    ) -> None:
        payload: Dict[str, Any] = {"callback_query_id": callback_query_id}
        if text:
            payload["text"] = text
        if show_alert:
            payload["show_alert"] = True
        try:
            await self.call("answerCallbackQuery", payload)
        except Exception:
            pass

    async def get_chat(self, chat_id: Union[int, str]) -> Dict[str, Any]:
        return await self.call("getChat", {"chat_id": chat_id})

    async def send_photo(
        self,
        chat_id: Union[int, str],
        photo_path: Path,
        caption: str = "",
        reply_markup: Optional[Dict[str, Any]] = None,
        parse_mode: str = "HTML",
    ) -> Dict[str, Any]:
        form = aiohttp.FormData()
        form.add_field("chat_id", str(chat_id))
        if caption:
            form.add_field("caption", caption)
            form.add_field("parse_mode", parse_mode)
        if reply_markup:
            form.add_field("reply_markup", json.dumps(reply_markup))
        with photo_path.open("rb") as f:
            data = f.read()
        form.add_field("photo", data, filename=photo_path.name, content_type="image/jpeg")
        return await self._post_multipart("sendPhoto", form)

    async def send_document(
        self,
        chat_id: Union[int, str],
        file_path: Path,
        caption: str = "",
        parse_mode: str = "HTML",
    ) -> Dict[str, Any]:
        form = aiohttp.FormData()
        form.add_field("chat_id", str(chat_id))
        if caption:
            form.add_field("caption", caption)
            form.add_field("parse_mode", parse_mode)
        with file_path.open("rb") as f:
            data = f.read()
        form.add_field("document", data, filename=file_path.name, content_type="application/octet-stream")
        return await self._post_multipart("sendDocument", form)
