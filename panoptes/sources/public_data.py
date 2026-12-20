"""Helpers for exact public directory lookups and concurrent register readers."""
from __future__ import annotations

import asyncio
import re

import httpx

from panoptes.names import plain
from panoptes.sources.base import API_HEADERS, patient_get


def key(value) -> str:
    return " ".join(re.findall(r"\w+", plain(str(value or ""))))


def bits(*values) -> str:
    return " · ".join(str(x).strip() for x in values if x is not None and str(x).strip())


def index_rows(rows, keys):
    """A key may point to several records. Index all of them in publication order."""
    index = {}
    for row in rows:
        for term in dict.fromkeys(keys(row)):
            if term:
                index.setdefault(term, []).append(row)
    return index


def link(value) -> str:
    return value if isinstance(value, str) and value.startswith(("https://", "http://")) else ""


async def json_get(ctx, url, params):
    r = await patient_get(ctx, url, params=params, headers=API_HEADERS, timeout=25)
    r.raise_for_status()
    data = await asyncio.to_thread(r.json)
    if not isinstance(data, dict) or data.get("error"):
        raise ValueError("Unexpected register response")
    return data


async def collect(ctx, source, entity, jobs):
    """Keep successful readers visible even if a sibling fails. Cancel pending work with the search."""
    async def run(label, reader):
        try:
            return await reader
        except (ValueError, KeyError, TypeError, IndexError, AttributeError, OSError, httpx.HTTPError) as exc:
            ctx.log(f"{source}: {label} failed ({type(exc).__name__})", "warning")
            ctx.partial.add((source, str(entity)))
            return None

    tasks = [asyncio.create_task(run(k, job)) for k, job in jobs.items()]
    succeeded = False
    try:
        for n, task in enumerate(asyncio.as_completed(tasks), 1):
            findings = await task
            ctx.progress(source, entity, n, len(tasks))
            if findings is not None:
                succeeded = True
                for finding in findings:
                    yield finding
        if tasks and not succeeded:
            raise ValueError("No register answered successfully")
    finally:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
