"""Names in every alphabet: 'Владимир Петров', '山田太郎', '김민수', 'Γιώργος Παππάς'.

Two jobs. Comparing: a name is compared letter by letter in the alphabet it is written in, and across alphabets by how it
is usually spelled in Latin letters, loosely enough for 'Sergey' and 'Sergei'. And searching: the ways the same name is
written elsewhere, so that a search in one alphabet also finds pages in the other."""
from __future__ import annotations

import json
import re
import unicodedata
from functools import lru_cache

from panoptes.models import translit

RANGES = (("latin", 0x41, 0x24F), ("latin", 0x1E00, 0x1EFF), ("greek", 0x370, 0x3FF), ("greek", 0x1F00, 0x1FFF), ("cyrillic", 0x400, 0x52F),
          ("armenian", 0x530, 0x58F), ("hebrew", 0x590, 0x5FF), ("arabic", 0x600, 0x6FF), ("arabic", 0x750, 0x77F), ("devanagari", 0x900, 0x97F),
          ("bengali", 0x980, 0x9FF), ("tamil", 0xB80, 0xBFF), ("thai", 0xE00, 0xE7F), ("georgian", 0x10A0, 0x10FF), ("kana", 0x3040, 0x30FF),
          ("kana", 0x31F0, 0x31FF), ("han", 0x3005, 0x3007), ("han", 0x3400, 0x9FFF), ("han", 0xF900, 0xFAFF), ("han", 0x20000, 0x323AF),
          ("hangul", 0xAC00, 0xD7AF), ("hangul", 0x1100, 0x11FF))
# an alphabet that belongs to one country says where somebody is from
COUNTRY = {"greek": "GR", "armenian": "AM", "hebrew": "IL", "devanagari": "IN", "bengali": "BD", "tamil": "IN", "thai": "TH",
           "georgian": "GE", "kana": "JP", "hangul": "KR"}
EAST_ASIAN = {"han", "kana", "hangul"}
# Chinese and Korean family names of two characters; all others are one
TWO_CHARACTER = {"欧阳", "歐陽", "司马", "司馬", "上官", "诸葛", "諸葛", "东方", "東方", "皇甫", "尉迟", "公孙", "公孫", "慕容", "令狐", "夏侯", "司徒",
                 "端木", "南宫", "南宮", "百里", "东郭", "남궁", "황보", "제갈", "선우", "독고"}
# how Koreans themselves spell their family names
KOREAN = {"김": "Kim", "이": "Lee", "박": "Park", "최": "Choi", "정": "Jung", "강": "Kang", "조": "Cho", "윤": "Yoon", "장": "Jang", "임": "Lim",
          "오": "Oh", "한": "Han", "신": "Shin", "서": "Seo", "권": "Kwon", "황": "Hwang", "안": "Ahn", "송": "Song", "류": "Ryu", "유": "Yoo",
          "전": "Jeon", "홍": "Hong", "고": "Ko", "문": "Moon", "양": "Yang", "손": "Son", "배": "Bae", "백": "Baek", "허": "Heo", "남": "Nam",
          "심": "Shim", "노": "Noh", "하": "Ha", "곽": "Kwak", "성": "Sung", "차": "Cha", "주": "Joo", "우": "Woo", "구": "Koo", "나": "Na",
          "민": "Min", "진": "Jin", "지": "Ji", "엄": "Eom", "채": "Chae", "원": "Won", "천": "Cheon", "방": "Bang", "공": "Kong", "현": "Hyun"}
LEADS = "g kk n d tt r m b pp s ss - j jj ch k t p h".split()
VOWELS = "a ae ya yae eo e yeo ye o wa wae oe yo u wo we wi yu eu ui i".split()
TAILS = "- k k k n n n t l k m l l l p l m p p t t ng t t k t p t".split()
CYRILLIC = {"а": "a", "б": "b", "в": "v", "г": "g", "ґ": "g", "д": "d", "е": "e", "ё": "e", "є": "ye", "ж": "zh", "з": "z", "и": "i", "і": "i",
            "ї": "yi", "й": "y", "к": "k", "л": "l", "м": "m", "н": "n", "о": "o", "п": "p", "р": "r", "с": "s", "т": "t", "у": "u", "ў": "u",
            "ф": "f", "х": "kh", "ц": "ts", "ч": "ch", "ш": "sh", "щ": "shch", "ъ": "", "ы": "y", "ь": "", "э": "e", "ю": "yu", "я": "ya",
            "ђ": "dj", "ј": "j", "љ": "lj", "њ": "nj", "ћ": "c", "џ": "dz", "қ": "k", "ғ": "g", "ә": "a", "ө": "o", "ү": "u", "ұ": "u", "ң": "n", "һ": "h"}
GREEK = {"α": "a", "β": "v", "γ": "g", "δ": "d", "ε": "e", "ζ": "z", "η": "i", "θ": "th", "ι": "i", "κ": "k", "λ": "l", "μ": "m", "ν": "n",
         "ξ": "x", "ο": "o", "π": "p", "ρ": "r", "σ": "s", "ς": "s", "τ": "t", "υ": "y", "φ": "f", "χ": "ch", "ψ": "ps", "ω": "o"}
TO_CYRILLIC = (("shch", "щ"), ("ou", "у"), ("sch", "щ"), ("zh", "ж"), ("kh", "х"), ("ts", "ц"), ("ch", "ч"), ("sh", "ш"), ("yu", "ю"), ("iu", "ю"), ("ya", "я"),
               ("ia", "ия"), ("yo", "ё"), ("ye", "е"), ("iy", "ий"), ("ey", "ей"), ("ay", "ай"), ("oy", "ой"), ("ei", "ей"), ("a", "а"), ("b", "б"),
               ("v", "в"), ("w", "в"), ("g", "г"), ("d", "д"), ("e", "е"), ("z", "з"), ("i", "и"), ("y", "ы"), ("j", "й"), ("k", "к"), ("l", "л"),
               ("m", "м"), ("n", "н"), ("o", "о"), ("p", "п"), ("r", "р"), ("s", "с"), ("t", "т"), ("u", "у"), ("f", "ф"), ("h", "х"), ("x", "кс"),
               ("c", "к"), ("q", "к"))
# family names that are written in Cyrillic at home
SLAVIC = re.compile(r"(ov|ev|yov|in|yn|sky|skiy|skyi|skii|ski|tsky|enko|chuk|shyn|ova|eva|ina|yna|skaya|ska|ovich|evich|yuk|iuk|ych|ykh|ikh)$")


def char_script(c: str) -> str | None:
    o = ord(c)
    return next((name for name, a, b in RANGES if a <= o <= b), None) if c.isalpha() or 0x3005 <= o <= 0x3007 else None


def script_of(text: str) -> str:
    """The alphabet most of the text is written in. Japanese mixes two: any kana makes it Japanese."""
    count: dict[str, int] = {}
    if text.isascii():
        return "latin"
    for c in text:
        s = char_script(c)
        if s:
            count[s] = count.get(s, 0) + 1
    if not count:
        return "latin"
    return "kana" if "kana" in count else max(count, key=count.get)


def keep_letters(s: str) -> str:
    """Lower case, accents off Latin, Greek and Cyrillic letters, every other alphabet left as it is written. Punctuation that
    isn't plain ASCII is dropped."""
    if s.isascii():
        return s.lower()
    s = translit(s)
    out = []
    for c in unicodedata.normalize("NFKC", s).lower():
        o = ord(c)
        if o < 0x80:
            out.append(c)
        elif o < 0x530 or 0x1E00 <= o <= 0x1FFF:
            base = "".join(x for x in unicodedata.normalize("NFKD", c) if not unicodedata.combining(x))
            out.append("".join(x for x in base if x.isascii() or char_script(x) not in (None, "latin")))
        elif c.isalnum() or unicodedata.category(c) in ("Mn", "Mc"):
            out.append(c)
        elif c in "・·　":
            out.append(" ")
    return "".join(out)


def east_asian_name(text: str) -> bool:
    """A whole name in Chinese, Japanese or Korean, which is written without a space: '山田太郎', '김민수'."""
    t = re.sub(r"[\s・·]", "", text)
    s = script_of(t)
    if s not in EAST_ASIAN or not all(char_script(c) in EAST_ASIAN or c == "ー" for c in t):
        return False
    return 2 <= len(t) <= (4 if s == "hangul" else 4 if s == "han" else 12) and not COMPANY.search(t)


COMPANY = re.compile(r"株式会社|有限会社|合同会社|有限公司|股份|集团|集團|公司|大学|大學|주식회사|㈜|기업|은행|銀行|银行")


def split_east_asian(name: str) -> tuple[str, str]:
    """(family name, given name) of a Chinese or Korean name written together."""
    t = re.sub(r"\s", "", name)
    n = 2 if t[:2] in TWO_CHARACTER and len(t) > 2 else 1
    return t[:n], t[n:]


KANA = dict(zip("あいうえおかきくけこさしすせそたちつてとなにぬねのはひふへほまみむめもやゆよらりるれろわゐゑをんがぎぐげござじずぜぞだぢづでどばびぶべぼぱぴぷぺぽゔ",
                "a i u e o ka ki ku ke ko sa shi su se so ta chi tsu te to na ni nu ne no ha hi fu he ho ma mi mu me mo ya yu yo ra ri ru re ro wa i e o n "
                "ga gi gu ge go za ji zu ze zo da ji zu de do ba bi bu be bo pa pi pu pe po vu".split()))
SMALL = {"ゃ": "ya", "ゅ": "yu", "ょ": "yo", "ぁ": "a", "ぃ": "i", "ぅ": "u", "ぇ": "e", "ぉ": "o"}


def romaji(kana: str) -> str:
    """Japanese syllables as they are spelled in passports: 'しょういちろう' -> 'shoichiro'."""
    out, double = "", False
    for c in unicodedata.normalize("NFKC", kana):
        c = chr(ord(c) - 0x60) if 0x30A1 <= ord(c) <= 0x30F4 else c       # katakana
        if c == "っ":
            double = True
            continue
        if c in SMALL:
            s = SMALL[c]
            if out.endswith(("shi", "chi", "ji")):
                out = out[:-1] + s.lstrip("y")
            elif out and out[-1] in "iueo":
                out = out[:-1] + s
            continue
        s = KANA.get(c, "")
        if double and s:
            s, double = ("t" if s.startswith("ch") else s[0]) + s, False
        out += s
    out = re.sub(r"oo|ou(?!e)", "o", out)                     # Ito, Ono, Ouchi, but Inoue
    return re.sub(r"(?<=[yhj])uu", "u", out)                  # Yuko, Shu, but Matsuura


# One-character family names of China, in both ways of writing
CHINESE = set("王李张張刘劉陈陳杨楊赵趙黄黃周吴吳徐孙孫胡朱高林何郭马馬罗羅梁宋郑鄭谢謝韩韓唐冯馮于董萧蕭程曹袁邓鄧许許傅沈曾彭吕呂苏蘇卢盧蒋蔣蔡贾賈丁魏薛叶葉阎閻余潘杜戴夏"
              "钟鍾汪田任姜范方石姚谭譚廖邹鄒熊金陆陸郝孔白崔康毛邱秦江史顾顧侯邵孟龙龍万萬段雷钱錢汤湯尹黎易常武乔喬贺賀赖賴龚龔文庞龐樊兰蘭殷施陶洪翟安颜顏倪严嚴牛温溫芦蘆"
              "季俞章鲁魯葛伍韦韋申尤毕畢聂聶丛叢焦向柳邢路岳齐齊沿梅莫庄莊辛管祝左涂谷祁时時舒耿牟卜詹关關苗凌费費纪紀靳盛童欧歐甄项項曲成游阳陽裴席卫衛查屈鲍鮑位覃霍翁隋植甘景薄"
              "习習单單包司柏宁寧柯阮桂闵閔解强強柴华華车車冉房边邊辜饶饒区區佘连連伏戚瞿臧巫古")


@lru_cache(maxsize=1)
def _japanese() -> tuple[dict, dict]:
    """(family names, given names): how each is read, the usual reading first. From Wikidata (CC0)."""
    from importlib.resources import files
    d = json.loads(files("panoptes").joinpath("assets/japanese_names.json").read_text(encoding="utf-8"))
    return tuple({k: v.split() for part in d[x].split(",") for k, _, v in [part.partition(" ")]} for x in ("family", "given"))


OLD_FORMS = str.maketrans("邊邉髙﨑澤齋齊齎濱國廣櫻眞惠瀨嶋嶌龍藏榮學會德澁釋條壽彌祐禮與萬圓寬", "辺辺高崎沢斎斉斎浜国広桜真恵瀬島島竜蔵栄学会徳渋釈条寿弥佑礼与万円寛")      # 渡邊 is read like 渡辺


def japanese_reading(name: str) -> tuple[str, list[str]] | None:
    """(family name, how the given name is read) of a Japanese name: '佐藤健一' -> ('Sato', ['Kenichi']). None when the characters
    aren't a Japanese family name followed by a Japanese given name."""
    family, given = _japanese()
    parts = re.split(r"[\s　・]+", name.strip())
    splits = [(parts[0], parts[1])] if len(parts) == 2 else [(name[:n], name[n:]) for n in (2, 3, 1, 4) if 0 < n < len(name)] if len(parts) == 1 else []
    for a, b in splits:
        last = family.get(a) or family.get(a.translate(OLD_FORMS)) or ([romaji(a)] if script_of(a) == "kana" and len(parts) == 2 else None)
        first = given.get(b) or given.get(b.translate(OLD_FORMS)) or ([romaji(b)] if b and all(char_script(c) == "kana" or c == "ー" for c in b) else None)
        if last and first:
            return last[0].capitalize(), [x.capitalize() for x in first[:3]]
    return None


def characters(name: str) -> list[str]:
    """The usual ways a Japanese name in Latin letters is written: 'Kenichi Sato' -> '佐藤健一', ... Many given names have dozens."""
    words = [re.sub(r"[^a-z]", "", keep_letters(w)) for w in name.split()]
    if len(words) != 2:
        return []
    family, given = _japanese()
    for last, first in ((words[1], words[0]), (words[0], words[1])):
        a = next((k for k, v in family.items() if v[0] == last and script_of(k) == "han"), None)      # listed by how many people bear them
        b = [k for k, v in given.items() if v[0] == first][:3]
        if a and b:
            return [a + x for x in b]
    return []


def _hangul(syllables: str) -> str:
    out = ""
    for c in syllables:
        i = ord(c) - 0xAC00
        if not 0 <= i < 11172:
            continue
        lead, vowel, tail = LEADS[i // 588], VOWELS[i % 588 // 28], TAILS[i % 28]
        out += lead.replace("-", "") + vowel + tail.replace("-", "")
    return out


def _letters(word: str, table: dict) -> str:
    out = "".join(table.get(c, c if c.isascii() else "") for c in keep_letters(word))
    return out[:1].upper() + out[1:]


UKRAINIAN = re.compile(r"[іїєґ]|^(володимир|олександр|микола|дмитро|михайло|петро|павло|ганна|олена|наталя|катерина|людмила|богдан|остап|тарас)\b", re.I)


def _cyrillic(word: str, ukrainian: bool = False) -> str:
    low = unicodedata.normalize("NFC", word).lower()
    if ukrainian:                                                # Volodymyr, Serhii: as in Ukrainian passports
        low = re.sub(r"ський$", "skyi", re.sub(r"ська$", "ska", low)).replace("зг", "zgh")
        low = re.sub(r"^[йєїюя]", lambda m: {"й": "y", "є": "ye", "ї": "yi", "ю": "yu", "я": "ya"}[m[0]], low)
        out = "".join({"и": "y", "г": "h", "й": "i", "ї": "i", "є": "ie", "ю": "iu", "я": "ia"}.get(c) or CYRILLIC.get(c, c if c.isascii() else "") for c in low)
        return out[:1].upper() + out[1:]
    out = "".join(CYRILLIC.get(c, c if c.isascii() else "") for c in low)
    out = re.sub(r"(iy|yy|yi)$", "y", out)                      # Зеленский, Чёрный, Зеленський
    return out[:1].upper() + out[1:]


def korean_order(name: str) -> list[str] | None:
    """'Son Heung-min' -> ['heungmin', 'son']: a hyphenated given name after a Korean or Chinese family name is one word."""
    w = name.lower().split()
    if len(w) != 2 or sum("-" in x for x in w) != 1:
        return None
    given, family = sorted(w, key=lambda x: "-" not in x)
    first = given.split("-")
    if w[0] != family or len(first) != 2 or max(map(len, first)) > 6:
        return None                                              # 'Anne-Marie Smith' keeps her two names
    return ["".join(first), family]


def latin_forms(name: str) -> list[str]:
    """How a name in another alphabet is written in Latin letters, the usual spelling first."""
    s = script_of(name)
    if s == "latin":
        return []
    if s == "hangul" and east_asian_name(name):
        family, given = split_east_asian(name)
        usual = KOREAN.get(family) or _hangul(family).capitalize()
        first = _hangul(given).capitalize()
        return list(dict.fromkeys([f"{first} {usual}", f"{usual} {first}"]))
    if s == "cyrillic":
        words = [_cyrillic(w, bool(UKRAINIAN.search(name))) for w in re.split(r"\s+", name.strip())]
        out = [" ".join(words)]
        if len(words) == 3 and re.search(r"(вич|вна|ична|ович|івна)$", name.split()[-1].lower()):
            out = [f"{words[1]} {words[0]}", " ".join(words)]       # 'Петров Иван Сергеевич': family, given, patronymic
        elif len(words) == 3 and re.search(r"(вич|вна|ична|івна)$", name.split()[1].lower()):
            out = [f"{words[0]} {words[2]}", " ".join(words)]
        return out
    if s == "greek":
        low = [re.sub("ου", "ou", re.sub("μπ", "b", re.sub("ντ", "nt", w))) for w in keep_letters(name).split()]
        return [" ".join(re.sub("oy", "ou", _letters(w, GREEK)) for w in low)]
    try:
        from anyascii import anyascii
    except ImportError:
        return []
    if s in ("han", "kana"):
        read, out = japanese_reading(name), []
        if read:
            last, first = read
            out = [f"{first[0]} {last}", f"{last} {first[0]}"] + [f"{x} {last}" for x in first[1:]]
        if s == "han" and east_asian_name(name):
            family, given = split_east_asian(name)
            if given and (family in CHINESE or family in TWO_CHARACTER):
                a, b = anyascii(family).capitalize(), anyascii(given).capitalize()
                chinese = [f"{a} {b}", f"{b} {a}"]                    # in China the family name stays first
                out = chinese + out if not read or len(name) == 2 else out + chinese
        if out or s == "han":
            return out
    if s == "kana" and not re.search(r"[\u3400-\u9fff]", name):
        words = [anyascii(w).capitalize() for w in re.split(r"[\s・]+", name.strip())]
        return [" ".join(words)] + ([" ".join(reversed(words))] if len(words) == 2 else [])
    if s in ("georgian", "armenian"):
        return [" ".join(anyascii(w).capitalize() for w in name.split())]
    return []                             # Arabic, Hebrew and Thai leave out or imply vowels: a guess would be somebody else


def home_forms(name: str, country: str | None = None) -> list[str]:
    """How a name in Latin letters is written at home: 'Sergei Petrov' -> 'Сергей Петров'."""
    if script_of(name) != "latin" or len(name.split()) < 2:
        return []
    last = keep_letters(name.split()[-1])
    if country not in ("RU", "UA", "BY", "BG", "KZ") and not (country is None and SLAVIC.search(last) and len(last) > 4
                                                              and _given_cyrillic(name.split()[0])):
        return []
    out = []
    for w in name.split():
        low = keep_letters(w)
        if not low.isalpha():
            return []
        word = _given_cyrillic(w)
        if not word:
            low = re.sub(r"(sky|skiy|skii|ski)$", "ский", low)
            low = re.sub(r"aya$", "ая", re.sub(r"skaya$", "ская", low))
            word = ""
            while low:
                if not low[0].isascii():
                    word, low = word + low[0], low[1:]
                    continue
                for a, b in TO_CYRILLIC:
                    if low.startswith(a):
                        word, low = word + b, low[len(a):]
                        break
                else:
                    low = low[1:]
        out.append(word[:1].upper() + word[1:])
    if re.search("[іїє]|^Володимир|^Олександр |^Микола|^Дмитро|^Михайло", " ".join(out)):
        out[-1] = re.sub("ский$", "ський", out[-1])
    return [" ".join(out)]


GIVEN_CYRILLIC = {}
for _line in ("александр aleksandr alexander alexandr|алексей alexey aleksey alexei aleksei|андрей andrey andrei|антон anton|артём artem artyom|борис boris|"
              "вадим vadim|валентин valentin|василий vasily vasiliy vasilii|виктор viktor victor|виталий vitaly vitaliy vitalii|владимир vladimir|"
              "владислав vladislav|вячеслав vyacheslav|геннадий gennady gennadiy|георгий georgy georgiy|григорий grigory grigoriy|даниил daniil|"
              "денис denis|дмитрий dmitry dmitriy dmitri dmitrii|евгений evgeny evgeniy yevgeny eugeny|егор egor yegor|иван ivan|игорь igor|илья ilya ilia|"
              "кирилл kirill|константин konstantin|лев lev|леонид leonid|максим maxim maksim|михаил mikhail|никита nikita|николай nikolay nikolai|олег oleg|"
              "павел pavel|пётр petr pyotr|роман roman|руслан ruslan|сергей sergey sergei|станислав stanislav|степан stepan|тимур timur|фёдор fedor fyodor|"
              "юрий yuri yury yuriy|ярослав yaroslav|анастасия anastasia anastasiya|анна anna|валентина valentina|вера vera|виктория viktoria victoria viktoriya|"
              "галина galina|дарья darya daria|екатерина ekaterina yekaterina|елена elena yelena|ирина irina|ксения ksenia kseniya|лариса larisa|любовь lyubov|"
              "людмила lyudmila ludmila|мария maria mariya|марина marina|надежда nadezhda|наталья natalia natalya nataliya|нина nina|ольга olga|оксана oksana|"
              "светлана svetlana|софья sofya sofia|татьяна tatyana tatiana|юлия yulia yuliya julia|володимир volodymyr|олександр oleksandr|сергій serhii serhiy|"
              "андрій andrii andriy|микола mykola|дмитро dmytro|михайло mykhailo|юрій yurii|олексій oleksii oleksiy|ігор ihor|тарас taras|богдан bohdan").split("|"):
    _home, *_spellings = _line.split()
    for _s in _spellings:
        GIVEN_CYRILLIC[_s] = _home


def _given_cyrillic(word: str) -> str | None:
    w = GIVEN_CYRILLIC.get(keep_letters(word))
    return w[:1].upper() + w[1:] if w else None


def loose(word: str) -> str:
    """One spelling for the ways a transcribed word is written: Sergey/Sergei, Yuri/Yury/Yuriy, Alexander/Aleksandr."""
    w = re.sub(r"[^a-z]", "", keep_letters(word))
    for a, b in (("shch", "sch"), ("ks", "x"), ("kh", "h"), ("ck", "k"), ("ts", "c"), ("tz", "c"), ("ph", "f"), ("w", "v"), ("j", "y"), ("iy", "y"), ("ii", "y"),
                 ("yy", "y"), ("yi", "y"), ("ey", "e"), ("ei", "e"), ("ye", "e"), ("yo", "e"), ("ia", "a"), ("ya", "a"), ("iu", "u"), ("yu", "u"), ("ou", "u"),
                 ("oo", "u"), ("ee", "i"), ("y", "i"), ("der", "dr")):
        w = w.replace(a, b)
    return re.sub(r"(.)\1+", r"\1", w)


def same_across(a: str, b: str) -> bool | None:
    """Are two names in different alphabets the same one? None when they are in the same alphabet, or can't be compared
    (an Arabic name and a Latin one)."""
    sa, sb = script_of(a), script_of(b)
    if sa == sb or (sa in EAST_ASIAN and sb in EAST_ASIAN):
        return None
    if sa != "latin" and sb != "latin":
        return None
    other, plain = (a, b) if sa != "latin" else (b, a)
    forms = latin_forms(other)
    if not forms or script_of(other) in EAST_ASIAN:
        return True if any(_same_words(f, plain) for f in forms) else None
    return any(_same_words(f, plain) for f in forms)


def may_be_the_same(shown: str, known: str) -> bool:
    """For two names in different alphabets: the same one, or too alike in what can be compared to call them different people.
    False for names in one alphabet, which are compared as they stand."""
    other, plain = (known, shown) if script_of(known) != "latin" else (shown, known)
    foreign = re.sub(r"[\W\d_A-Za-z\u00c0-\u024f]+", "", other)
    if not foreign:
        return False
    if other is known and foreign in re.sub(r"\s+", "", shown):
        return True                                             # 'Son HeungMin(손흥민)' shows both
    latin = " ".join(re.findall(r"[A-Za-z\u00c0-\u024f][A-Za-z\u00c0-\u024f'\-]*", plain))
    if not latin or script_of(other) == "latin":
        return False
    forms = latin_forms(other)
    if forms:
        family = {loose(w) for f in forms for w in f.split()} if script_of(other) in EAST_ASIAN else set()
        return any(_same_words(f, latin) for f in forms) or any(len(w) > 2 and w in family for w in map(loose, latin.split()))
    try:
        from anyascii import anyascii
    except ImportError:
        return True
    mine, theirs = ({re.sub(r"[aeiouywh'`]|(?<=(.))\1", "", keep_letters(w)) for w in re.split(r"[\s\-]+", t)} for t in (latin, anyascii(other)))
    return any(len(w) > 1 and w in theirs for w in mine)


def _same_words(a: str, b: str) -> bool:
    x, y = [loose(w) for w in a.split()], [loose(w) for w in re.sub(r"-", "", b).split()]
    x, y = [w for w in x if w], [w for w in y if w]
    if len(x) < 2 or len(y) < 2:
        return False
    if "".join(y) in (loose("".join(a.split())), loose("".join(reversed(a.split())))):
        return True                                             # 'Heung Min Son' is 'Heungmin Son'
    if "".join(sorted(x)) == "".join(sorted(y)) and set(x) == set(y):
        return True
    return {x[0], x[-1]} <= set(y) or {y[0], y[-1]} <= set(x)
