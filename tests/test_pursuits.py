"""Competition and hobby records found by name are pages like any other: each shows a name, country and birth year."""
import asyncio

from panoptes.models import Entity
from panoptes.sources.pursuits import PursuitsSource

FIDE = """<table><tbody><tr>
<td data-label="FIDEID" class="box-div">100</td>
<td data-label="Name"><a href=/profile/100 class="found_name">Doe, Jane</a></td>
<td data-label="title">WIM </td><td data-label="Train. Ttl."></td>
<td class="flag-wrapper"><img src="/svg/ISL.svg" alt="ISL">ISL</td>
<td data-label="Rtg">2101</td><td data-label="Rtg">0</td><td data-label="Rtg">2050</td>
<td data-label="B-Year">1990</td></tr>
<tr><td data-label="FIDEID">200</td><td data-label="Name"><a href=/profile/200>Doe, Jack</a></td>
<td data-label="B-Year">1971</td></tr></tbody></table>"""


class Resp:
    def __init__(self, text="", data=None):
        self.status_code, self.text, self._d = 200, text, data or {}

    def json(self):
        return self._d


class Ctx:
    async def get(self, url, **kw):
        if "fide" in url:
            return Resp(FIDE)
        if "worldcube" in url:
            return Resp(data={"result": [{"wca_id": "2015DOEJ01", "name": "Jane Doe", "country": {"name": "Iceland"}},
                                         {"wca_id": "2016SMIT01", "name": "Janet Smith"}]})
        return Resp(data={})


def test_name_searches_of_competition_records_keep_only_the_same_name():
    fs = asyncio.run(_collect())
    pages = {f.value for f in fs if f.category == "account"}
    assert pages == {"https://ratings.fide.com/profile/100", "https://www.worldcubeassociation.org/persons/2015DOEJ01"}
    fide = {f.title: f.value for f in fs if f.url == "https://ratings.fide.com/profile/100"}
    assert fide["FIDE chess country"] == "Iceland" and fide["FIDE chess born"] == "1990"
    assert fide["FIDE chess rating"] == "standard 2101, blitz 2050"


async def _collect():
    return [f async for f in PursuitsSource().search(Entity("name", "Jane Doe"), Ctx())]
