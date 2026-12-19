"""Things that aren't people or places: file hashes, vehicles (VIN) and network hardware (MAC addresses)."""
from __future__ import annotations

import httpx

from panoptes.detect import valid_vin
from panoptes.models import Entity, Finding
from panoptes.sources.base import API_HEADERS, Context, Source


class HashLookupSource(Source):
    name = "hash-lookup"
    kinds = ("hash",)
    description = "File hashes (MD5, SHA-1, SHA-256): known software it belongs to (CIRCL hashlookup / NSRL), trust score"

    async def search(self, entity: Entity, ctx: Context):
        h = entity.value.lower()
        algo = {32: "md5", 40: "sha1", 64: "sha256"}.get(len(h))
        if not algo:
            return
        base = dict(source=self.name, target=entity)
        vt = f"https://www.virustotal.com/gui/file/{h}"
        yield Finding(category="lead", title="VirusTotal", value=vt, url=vt, confidence=0.4, **base)
        try:
            r = await ctx.get(f"https://hashlookup.circl.lu/lookup/{algo}/{h}", headers=API_HEADERS, timeout=20)
            d = r.json() if r.status_code == 200 else {}
        except (httpx.HTTPError, ValueError):
            return
        if not d.get("FileName") and not d.get("SHA-1"):
            return
        url = f"https://hashlookup.circl.lu/lookup/{algo}/{h}"
        if d.get("KnownMalicious"):
            yield Finding(category="threat", title="Known malicious file", value=str(d["KnownMalicious"]), confidence=0.9,
                          url=url, data={"severity": "high"}, **base)
        if d.get("FileName"):
            yield Finding(category="file", title="Known file name", value=d["FileName"], url=url, confidence=0.9,
                          data={"size": d.get("FileSize"), "trust": d.get("hashlookup:trust")}, **base)
        p = d.get("ProductCode") if isinstance(d.get("ProductCode"), dict) else {}
        if p.get("ProductName"):
            yield Finding(category="software", title="Part of", value=" ".join(
                str(x) for x in (p["ProductName"], p.get("ProductVersion")) if x), url=url, confidence=0.9, **base)
        for parent in (d.get("parents") or [])[:5]:
            name = parent.get("PackageName") or parent.get("FileName")
            if name:
                yield Finding(category="software", title="Included in package", value=" ".join(
                    str(x) for x in (name, parent.get("PackageVersion")) if x), confidence=0.85, url=url,
                    data={"maintainer": parent.get("PackageMaintainer")}, **base)
        for other in ("MD5", "SHA-1", "SHA-256"):
            if d.get(other) and d[other].lower() != h:
                yield Finding(category="file", title=f"{other} of the same file", value=d[other].lower(), confidence=0.95,
                              **base)


VIN_FIELDS = [("Make", "Make"), ("Model", "Model"), ("ModelYear", "Model year"), ("Trim", "Trim"),
              ("BodyClass", "Body"), ("VehicleType", "Type"), ("Manufacturer", "Manufacturer"),
              ("FuelTypePrimary", "Fuel"), ("DisplacementL", "Engine (litres)"), ("EngineHP", "Horsepower"),
              ("DriveType", "Drive"), ("TransmissionStyle", "Transmission"), ("Doors", "Doors")]


class VINSource(Source):
    name = "vin"
    kinds = ("vin",)
    description = "Vehicles: decodes a VIN (make, model, year, plant, engine) and lists safety recalls (US NHTSA)"

    async def search(self, entity: Entity, ctx: Context):
        base = dict(source=self.name, target=entity)
        try:
            r = await ctx.get(f"https://vpic.nhtsa.dot.gov/api/vehicles/DecodeVinValues/{entity.value}",
                              params={"format": "json"}, headers=API_HEADERS, timeout=30)
            d = (r.json().get("Results") or [{}])[0] if r.status_code == 200 else {}
        except (httpx.HTTPError, ValueError):
            return
        url = f"https://vpic.nhtsa.dot.gov/decoder/Decoder?VIN={entity.value}"
        # the check digit and the model year are written the American way only for cars sold there
        american = valid_vin(entity.value)
        for key, label in VIN_FIELDS:
            if d.get(key):
                doubt = key == "ModelYear" and not american
                yield Finding(category="vehicle", title=f"Vehicle {label.lower()}", value=str(d[key]), confidence=0.3 if doubt else 0.95,
                              url=url, data={"note": "this VIN isn't an American one, and other makers often don't write the "
                                                     "year into it"} if doubt else {}, **base)
        plant = ", ".join(x for x in (d.get("PlantCity"), d.get("PlantState"), d.get("PlantCountry")) if x)
        if plant:
            yield Finding(category="vehicle", title="Built in", value=plant.title(), confidence=0.95, url=url, **base)
        if not (d.get("Make") and d.get("Model") and d.get("ModelYear")):
            return
        try:
            r = await ctx.get("https://api.nhtsa.gov/recalls/recallsByVehicle", headers=API_HEADERS, timeout=30,
                              params={"make": d["Make"], "model": d["Model"], "modelYear": d["ModelYear"]})
            recalls = r.json().get("results") or [] if r.status_code == 200 else []
        except (httpx.HTTPError, ValueError):
            return
        for x in recalls[:15]:
            yield Finding(category="record", title="Safety recall (this model)", value=f"{x.get('Component')}: "
                          f"{(x.get('Summary') or '')[:200]}", confidence=0.8, url="https://www.nhtsa.gov/recalls",
                          data={"campaign": x.get("NHTSACampaignNumber"), "remedy": (x.get("Remedy") or "")[:300],
                                "note": "applies to this model and year; whether this vehicle was repaired isn't public"},
                          **base)


class MacVendorSource(Source):
    name = "mac-vendor"
    kinds = ("bssid",)
    description = "Hardware maker of a MAC address / Wi-Fi BSSID, and whether it is a randomised (private) address"

    async def search(self, entity: Entity, ctx: Context):
        mac = entity.value.replace(":", "").replace("-", "")
        base = dict(source=self.name, target=entity)
        try:
            private = bool(int(mac[:2], 16) & 2)
        except ValueError:
            return
        if private:
            yield Finding(category="network", title="Address type", value="Randomised or locally administered (private) - "
                          "not assigned to a manufacturer", confidence=0.95, **base)
            return
        try:
            r = await ctx.get(f"https://api.maclookup.app/v2/macs/{mac}", headers=API_HEADERS, timeout=20)
            d = r.json() if r.status_code == 200 else {}
        except (httpx.HTTPError, ValueError):
            return
        if d.get("found"):
            yield Finding(category="network", title="Hardware manufacturer", value=d.get("company") or "", confidence=0.95,
                          url="https://maclookup.app/", data={"manufacturer_address": d.get("address"), "block": f"{d.get('blockStart')} - {d.get('blockEnd')}"}, **base)
