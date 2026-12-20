"""The same name in the other alphabet, followed as a lead: most directories, registers and sites know only one of them."""
from __future__ import annotations

from panoptes import scripts
from panoptes.models import Entity, Finding
from panoptes.sources.base import Context, Source

NAMES = {"cyrillic": "Cyrillic", "greek": "Greek", "hangul": "Korean", "han": "Chinese characters", "kana": "Japanese", "georgian": "Georgian", "armenian": "Armenian"}
# how often the usual transcription is the one the person uses: Koreans choose their own spelling, and characters have several readings
SURE = {"cyrillic": 0.75, "greek": 0.7, "georgian": 0.75, "armenian": 0.7, "kana": 0.7, "hangul": 0.62, "han": 0.45}


class AlphabetSource(Source):
    name = "other-alphabets"
    kinds = ("name",)
    description = "The same name in Latin letters or in Cyrillic ('Сергей Петров', 'Sergei Petrov'; '김민수', 'Minsu Kim'; '佐藤健一', 'Kenichi Sato'), searched as well"

    async def search(self, entity: Entity, ctx: Context):
        # only a name that was given or is established: a form of a form, or of every stranger met on the way, leads nowhere
        if ctx.report is not None and ctx.report.entities and not any(d == 0 and e.key() == entity.key() for e, d, _ in ctx.report.entities.values()):
            return
        script = scripts.script_of(entity.value)
        follow, limit = 1, 2
        if script == "latin":
            country = ctx.knowledge.country_code() if ctx.knowledge else None
            forms, title, conf = scripts.home_forms(entity.value, country), "Name in Cyrillic", 0.65
            if not forms and country in (None, "JP"):
                # a given name can be written in dozens of ways: shown as possibilities, not followed
                forms, title, conf, follow, limit = scripts.characters(entity.value), "Possible spelling in Japanese characters", 0.3, 0, 3
        else:
            forms, title, conf = scripts.latin_forms(entity.value), "Name in Latin letters", SURE.get(script, 0.5)
        japanese = scripts.japanese_reading(entity.value) if script == "han" else None
        if japanese and forms:
            conf, limit = 0.6 if len(japanese[1]) == 1 else 0.5, 4
        for i, form in enumerate(forms[:limit]):
            note = (f"one of the usual ways to write {entity.value} in Japanese" if not follow else "how the name is usually written at home" if script == "latin" else
                    f"how the name is usually read in {'Japanese' if japanese and form.split()[-1 if i != 1 else 0] == japanese[0] else 'Chinese'}" if script == "han"
                    else f"the usual spelling of the {NAMES.get(script, 'original')} name")
            yield Finding(category="alias", title=title, value=form, source=self.name, target=entity, confidence=conf if not i else round(conf - 0.1, 2),
                          pivots=[Entity("name", form, exact=entity.exact)] if i < follow else [], data={"note": note})
