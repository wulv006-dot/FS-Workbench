"""One HTTP connection pool per running chat client."""
from contextlib import asynccontextmanager

import aiohttp


@asynccontextmanager
async def request_session(shared):
    if shared is not None:
        yield shared
    else:
        async with aiohttp.ClientSession() as session:
            yield session
