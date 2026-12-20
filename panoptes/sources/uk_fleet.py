"""UK Marine Management Organisation monthly fishing vessel lists."""
from __future__ import annotations

import asyncio
import io
import re
import xml.etree.ElementTree as ET
import zipfile

from panoptes.models import Finding
from panoptes.sources.base import Source, patient_get
from panoptes.sources.public_data import bits, collect, index_rows, key

PAGE = "https://www.gov.uk/government/statistical-data-sets/uk-fishing-vessel-lists"
BOOK = re.compile(r'https://assets\.publishing\.service\.gov\.uk/media/[\w-]+/[^"<>/]*?'
                  r'(under|over)[_ -]*10[_ -]*m[^"<>/]*\.xlsx', re.I)


def latest(text):
    """The publication page is newest first. The two size classes have separate files."""
    files = {}
    for m in BOOK.finditer(text):
        files.setdefault(m[1].lower(), m[0])
    return files


def fleet(content):
    """Read the published first sheet with the standard library, retaining sparse column positions."""
    try:
        with zipfile.ZipFile(io.BytesIO(content)) as archive:
            def read(path):
                if archive.getinfo(path).file_size > 24_000_000:
                    raise ValueError("Unexpectedly large fleet sheet")
                return archive.read(path)
            strings = ["".join(node.itertext()).strip() for node in ET.fromstring(read("xl/sharedStrings.xml"))]
            sheet = read("xl/worksheets/sheet1.xml")
    except (zipfile.BadZipFile, ET.ParseError) as exc:
        raise ValueError("Invalid fleet workbook") from exc
    records, heading, valid = [], "", False
    try:
        for _, node in ET.iterparse(io.BytesIO(sheet)):
            if not node.tag.endswith("}row"):
                continue
            values = {}
            for cell in node:
                text = cell.findtext("{*}v")
                if text:
                    values[cell.get("r").rstrip("0123456789")] = strings[int(text)] if cell.get("t") == "s" else text
            node.clear()
            if not heading:
                heading = values.get("A", "")
            if not valid:
                valid = key(values.get("E")) == "vessel name" and "port letters" in key(values.get("D"))
                continue
            if values.get("E") and values.get("D"):
                records.append(values)
    except ET.ParseError as exc:
        raise ValueError("Invalid fleet sheet") from exc
    if not records:
        raise ValueError("Unrecognised fleet columns")

    def terms(row):
        yield ("name", key(row["E"]))
        for column in ("D", "F"):
            if row.get(column):
                yield ("number", key(row[column]).replace(" ", ""))
    return heading, index_rows(records, terms)


class UKFleetSource(Source):
    name = "uk-fleet"
    kinds = ("ship",)
    description = "UK fishing fleet by vessel name, port number or registry number, including licence categories"

    async def search(self, entity, ctx):
        country, sep, text = entity.value.partition(":")
        if sep and country.upper() not in ("UK", "GB"):
            return
        query = key(text if sep else country)
        if not query:
            return

        async def index():
            r = await patient_get(ctx, PAGE, timeout=25)
            r.raise_for_status()
            return latest(r.text)

        files = await ctx.once(PAGE, index)
        jobs = {size: self._read(entity, ctx, query, files.get(size)) for size in ("under", "over")}
        async for finding in collect(ctx, self.name, entity, jobs):
            yield finding

    async def _read(self, e, ctx, query, url):
        if not url:
            raise ValueError("Missing monthly list")

        async def load():
            r = await patient_get(ctx, url, timeout=35)
            r.raise_for_status()
            return await asyncio.to_thread(fleet, r.content)

        heading, index = await ctx.once(url, load)
        out = []
        matches = {id(r): (r, False) for r in index.get(("name", query), ())}
        for r in index.get(("number", query.replace(" ", "")), ()):
            matches[id(r)] = r, True
        for r, by_number in matches.values():
            length = r.get("I", "")
            if length:
                try:
                    length = f"{float(length):g} m"
                except ValueError:
                    pass
            value = bits(r["E"], r["D"], r.get("F"), r.get("C"), r.get("B"),
                         length, r.get("N"), r.get("G"), r.get("Q"))
            out.append(Finding("vehicle", "Fishing vessel (UK)", value, self.name, e, .95 if by_number else .6, PAGE,
                               data={"registration": r.get("F"), "port_number": r["D"], "home_port": r.get("C"),
                                     "licence": r.get("G"), "category": r.get("Q"), "producer": r.get("H"),
                                     "built": r.get("N"), "power_kw": r.get("L"), "shellfish": r.get("R"),
                                     "scallop": r.get("S"), "edition": heading, "workbook": url}))
        return out
