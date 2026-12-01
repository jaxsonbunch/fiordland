import asyncio
import functools


def run(coro):
    """Run a coroutine to completion. Keeps the suite free of pytest plugins."""
    return asyncio.run(coro)


def sync(fn):
    """Decorator that lets a test be written as an async function."""

    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        return asyncio.run(fn(*args, **kwargs))

    return wrapper
