"""Rebuilds panoptes/assets/places.json: which country a town is in, for towns whose name leaves no doubt about it.

Data: GeoNames (https://www.geonames.org), CC BY 4.0. Run by hand when the list should be refreshed."""
import io
import json
import re
import sys
import urllib.request
import zipfile
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from panoptes.names import plain  # noqa: E402

NORDIC = {"IS", "NO", "SE", "DK", "FI", "FO"}                # smaller towns too: their directories are searched by town
# 'í Kópavogi', 'á Selfossi': how Icelandic writes the town in an address
DATIVE = (("vogur", "vogi"), ("fjordur", "firdi"), ("baer", "bae"), ("foss", "fossi"), ("nes", "nesi"), ("stadir", "stodum"),
          ("dalur", "dal"), ("vellir", "vollum"), ("holmur", "holmi"), ("vogar", "vogum"), ("sandur", "sandi"),
          ("laugar", "laugum"), ("bakki", "bakka"))


def key(text):
    return " ".join(re.findall(r"\w+", plain(text)))


def rows(name):
    with urllib.request.urlopen(f"https://download.geonames.org/export/dump/{name}.zip", timeout=300) as r:
        archive = zipfile.ZipFile(io.BytesIO(r.read()))
    for line in io.TextIOWrapper(archive.open(name + ".txt"), encoding="utf-8"):
        c = line.rstrip("\n").split("\t")
        yield c[1], c[2], c[3].split(","), c[8], int(c[14] or 0)


def build():
    people, keep = defaultdict(Counter), set()
    for name, ascii_name, _, cc, size in rows("cities500"):
        names = {key(name), key(ascii_name)}
        for k in names:
            people[k][cc] += max(size, 300)
        if size >= 15000 or cc in NORDIC:
            keep |= names
    for _, _, others, cc, size in rows("cities15000"):       # Copenhagen, Gothenburg, Warszawa
        if size < 250_000:
            continue
        for other in others:
            k = key(other)
            if re.fullmatch(r"[a-z ]{4,}", k) and not other.isupper() and k not in keep:
                people[k][cc] += size // 20
                keep.add(k)
    out = defaultdict(set)
    for k in keep:
        cc, most = people[k].most_common(1)[0]
        if len(k) > 2 and not k.isdigit() and most >= 8 * (sum(people[k].values()) - most):
            out[cc].add(k)
    for k in list(out["IS"]):
        out["IS"] |= {k[:-len(a)] + b for a, b in DATIVE if k.endswith(a)}
    return {cc: "|".join(sorted(v)) for cc, v in sorted(out.items())}


if __name__ == "__main__":
    (ROOT / "panoptes/assets/places.json").write_text(
        json.dumps(build(), ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8", newline="\n")
