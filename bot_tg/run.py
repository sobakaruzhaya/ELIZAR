"""Start the Telegram bot and the loopback import server."""

import asyncio
import logging

import uvicorn

from app.bot_instance import bot, dp
from app.handlers import router
from app.local_api import app


async def main():
    dp.include_router(router)
    server = uvicorn.Server(uvicorn.Config(
        app, host="127.0.0.1", port=8765, proxy_headers=False, access_log=False,
    ))
    api = asyncio.create_task(server.serve())
    try:
        while not server.started:
            if api.done():
                await api
                raise RuntimeError("Local import API could not start")
            await asyncio.sleep(0.05)
        polling = asyncio.create_task(dp.start_polling(bot, handle_signals=False))
        try:
            done, _ = await asyncio.wait((api, polling), return_when=asyncio.FIRST_COMPLETED)
            for task in done:
                task.result()
        finally:
            if not polling.done():
                await dp.stop_polling()
                await polling
    finally:
        server.should_exit = True
        await api


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass
