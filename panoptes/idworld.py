"""National ID numbers outside the Nordic and Baltic countries, read on this computer.

Many of them say when, where and as what somebody was registered. `world_readings` gives every number a text can be, in the same shape as
`sources/idnumbers.readings`, with `place` (where it was issued) and `plain`: whether the number gives itself away as it is written, or only
fits once somebody says it is an ID number (eleven plain digits are more often a phone number)."""
from __future__ import annotations

import datetime as dt
import re


def _pairs(text: str) -> dict[str, str]:
    return dict(x.split("=") for x in text.split("|"))


CHINA = _pairs("11=Beijing|12=Tianjin|13=Hebei|14=Shanxi|15=Inner Mongolia|21=Liaoning|22=Jilin|23=Heilongjiang|31=Shanghai|32=Jiangsu|33=Zhejiang|34=Anhui|35=Fujian|"
               "36=Jiangxi|37=Shandong|41=Henan|42=Hubei|43=Hunan|44=Guangdong|45=Guangxi|46=Hainan|50=Chongqing|51=Sichuan|52=Guizhou|53=Yunnan|54=Tibet|61=Shaanxi|"
               "62=Gansu|63=Qinghai|64=Ningxia|65=Xinjiang|81=Hong Kong|82=Macau|83=Taiwan")
INDONESIA = _pairs("11=Aceh|12=North Sumatra|13=West Sumatra|14=Riau|15=Jambi|16=South Sumatra|17=Bengkulu|18=Lampung|19=Bangka Belitung|21=Riau Islands|31=Jakarta|"
                   "32=West Java|33=Central Java|34=Yogyakarta|35=East Java|36=Banten|51=Bali|52=West Nusa Tenggara|53=East Nusa Tenggara|61=West Kalimantan|"
                   "62=Central Kalimantan|63=South Kalimantan|64=East Kalimantan|65=North Kalimantan|71=North Sulawesi|72=Central Sulawesi|73=South Sulawesi|"
                   "74=Southeast Sulawesi|75=Gorontalo|76=West Sulawesi|81=Maluku|82=North Maluku|91=Papua|92=West Papua|93=South Papua|94=Central Papua|"
                   "95=Highland Papua|96=Southwest Papua")
MALAYSIA = _pairs("01=Johor|21=Johor|22=Johor|23=Johor|24=Johor|02=Kedah|25=Kedah|26=Kedah|27=Kedah|03=Kelantan|28=Kelantan|29=Kelantan|04=Malacca|30=Malacca|"
                  "05=Negeri Sembilan|31=Negeri Sembilan|59=Negeri Sembilan|06=Pahang|32=Pahang|33=Pahang|07=Penang|34=Penang|35=Penang|08=Perak|36=Perak|37=Perak|38=Perak|"
                  "39=Perak|09=Perlis|40=Perlis|10=Selangor|41=Selangor|42=Selangor|43=Selangor|44=Selangor|11=Terengganu|45=Terengganu|46=Terengganu|12=Sabah|47=Sabah|"
                  "48=Sabah|49=Sabah|13=Sarawak|50=Sarawak|51=Sarawak|52=Sarawak|53=Sarawak|14=Kuala Lumpur|54=Kuala Lumpur|55=Kuala Lumpur|56=Kuala Lumpur|57=Kuala Lumpur|"
                  "15=Labuan|58=Labuan|16=Putrajaya")
EGYPT = _pairs("01=Cairo|02=Alexandria|03=Port Said|04=Suez|11=Damietta|12=Dakahlia|13=Sharqia|14=Qalyubia|15=Kafr El Sheikh|16=Gharbia|17=Monufia|18=Beheira|19=Ismailia|"
               "21=Giza|22=Beni Suef|23=Fayoum|24=Minya|25=Asyut|26=Sohag|27=Qena|28=Aswan|29=Luxor|31=Red Sea|32=New Valley|33=Matrouh|34=North Sinai|35=South Sinai|"
               "88=abroad")
TAIWAN = _pairs("A=Taipei|B=Taichung|C=Keelung|D=Tainan|E=Kaohsiung|F=New Taipei|G=Yilan|H=Taoyuan|I=Chiayi City|J=Hsinchu County|K=Miaoli|L=Taichung County|M=Nantou|"
                "N=Changhua|O=Hsinchu City|P=Yunlin|Q=Chiayi County|R=Tainan County|S=Kaohsiung County|T=Pingtung|U=Hualien|V=Taitung|W=Kinmen|X=Penghu|"
                "Y=Yangmingshan|Z=Lienchiang")
TAIWAN_VALUE = dict(zip("ABCDEFGHJKLMNPQRSTUVXYWZIO", range(10, 36)))
MEXICO = _pairs("AS=Aguascalientes|BC=Baja California|BS=Baja California Sur|CC=Campeche|CL=Coahuila|CM=Colima|CS=Chiapas|CH=Chihuahua|DF=Mexico City|DG=Durango|"
                "GT=Guanajuato|GR=Guerrero|HG=Hidalgo|JC=Jalisco|MC=State of Mexico|MN=Michoacán|MS=Morelos|NT=Nayarit|NL=Nuevo León|OC=Oaxaca|PL=Puebla|QT=Querétaro|"
                "QR=Quintana Roo|SP=San Luis Potosí|SL=Sinaloa|SR=Sonora|TC=Tabasco|TS=Tamaulipas|TL=Tlaxcala|VZ=Veracruz|YN=Yucatán|ZS=Zacatecas|NE=abroad")
ROMANIA = _pairs(
    "01=Alba|02=Arad|03=Argeș|04=Bacău|05=Bihor|06=Bistrița-Năsăud|07=Botoșani|08=Brașov|09=Brăila|10=Buzău|11=Caraș-Severin|12=Cluj|13=Constanța|14=Covasna|"
    "15=Dâmbovița|16=Dolj|17=Galați|18=Gorj|19=Harghita|20=Hunedoara|21=Ialomița|22=Iași|23=Ilfov|24=Maramureș|25=Mehedinți|26=Mureș|27=Neamț|28=Olt|29=Prahova|"
    "30=Satu Mare|31=Sălaj|32=Sibiu|33=Suceava|34=Teleorman|35=Timiș|36=Tulcea|37=Vaslui|38=Vâlcea|39=Vrancea|40=Bucharest|41=Bucharest|42=Bucharest|43=Bucharest|"
    "44=Bucharest|45=Bucharest|46=Bucharest|51=Călărași|52=Giurgiu")
YUGOSLAVIA = {"1": "Bosnia and Herzegovina", "2": "Montenegro", "3": "Croatia", "4": "North Macedonia", "5": "Slovenia", "7": "Serbia", "8": "Vojvodina, Serbia", "9": "Kosovo"}
PAKISTAN = {"1": "Khyber Pakhtunkhwa", "2": "the former tribal areas", "3": "Punjab", "4": "Sindh", "5": "Balochistan", "6": "Islamabad", "7": "Gilgit-Baltistan", "8": "Azad Kashmir"}
BRAZIL = {"0": "Rio Grande do Sul", "1": "Brasília, Goiás, Mato Grosso or Tocantins", "2": "the Amazon states", "3": "Ceará, Maranhão or Piauí",
          "4": "Alagoas, Paraíba, Pernambuco or Rio Grande do Norte", "5": "Bahia or Sergipe", "6": "Minas Gerais", "7": "Rio de Janeiro or Espírito Santo", "8": "São Paulo",
          "9": "Paraná or Santa Catarina"}
CANADA = {"1": "the Atlantic provinces", "2": "Quebec", "3": "Quebec", "4": "Ontario", "5": "Ontario", "6": "the Prairies", "7": "British Columbia or Yukon",
          "8": "a business", "9": "a temporary resident"}
PAN = {"P": "a person", "C": "a company", "H": "a family (HUF)", "F": "a partnership", "A": "an association", "T": "a trust", "B": "a body of individuals",
       "L": "a local authority", "J": "an artificial legal person", "G": "the government"}
VIETNAM = _pairs("001=Hanoi|002=Hà Giang|004=Cao Bằng|006=Bắc Kạn|008=Tuyên Quang|010=Lào Cai|011=Điện Biên|012=Lai Châu|014=Sơn La|015=Yên Bái|017=Hòa Bình|019=Thái Nguyên|"
                 "020=Lạng Sơn|022=Quảng Ninh|024=Bắc Giang|025=Phú Thọ|026=Vĩnh Phúc|027=Bắc Ninh|030=Hải Dương|031=Hải Phòng|033=Hưng Yên|034=Thái Bình|035=Hà Nam|036=Nam Định|"
                 "037=Ninh Bình|038=Thanh Hóa|040=Nghệ An|042=Hà Tĩnh|044=Quảng Bình|045=Quảng Trị|046=Huế|048=Đà Nẵng|049=Quảng Nam|051=Quảng Ngãi|052=Bình Định|054=Phú Yên|"
                 "056=Khánh Hòa|058=Ninh Thuận|060=Bình Thuận|062=Kon Tum|064=Gia Lai|066=Đắk Lắk|067=Đắk Nông|068=Lâm Đồng|070=Bình Phước|072=Tây Ninh|074=Bình Dương|"
                 "075=Đồng Nai|077=Bà Rịa-Vũng Tàu|079=Ho Chi Minh City|080=Long An|082=Tiền Giang|083=Bến Tre|084=Trà Vinh|086=Vĩnh Long|087=Đồng Tháp|089=An Giang|"
                 "091=Kiên Giang|092=Cần Thơ|093=Hậu Giang|094=Sóc Trăng|095=Bạc Liêu|096=Cà Mau")
ITALY_ABROAD = _pairs("Z100=Albania|Z102=Austria|Z103=Belgium|Z104=Bulgaria|Z110=France|Z112=Germany|Z114=the United Kingdom|Z115=Greece|Z127=Poland|Z129=Romania|"
                      "Z131=Spain|Z133=Switzerland|Z138=Ukraine|Z140=Moldova|Z154=Russia|Z210=China|Z216=the Philippines|Z222=India|Z236=Pakistan|Z249=Bangladesh|"
                      "Z330=Morocco|Z335=Nigeria|Z336=Egypt|Z343=Senegal|Z352=Tunisia|Z404=the United States|Z600=Argentina|Z602=Brazil|Z604=Colombia|Z605=Ecuador|Z611=Peru")
# the first three digits of a US social security number say which state issued it, until 2011
SSN = ((3, "New Hampshire"), (7, "Maine"), (9, "Vermont"), (34, "Massachusetts"), (39, "Rhode Island"), (49, "Connecticut"), (134, "New York"), (158, "New Jersey"),
       (211, "Pennsylvania"), (220, "Maryland"), (222, "Delaware"), (231, "Virginia"), (236, "West Virginia"), (246, "North Carolina"), (251, "South Carolina"),
       (260, "Georgia"), (267, "Florida"), (302, "Ohio"), (317, "Indiana"), (361, "Illinois"), (386, "Michigan"), (399, "Wisconsin"), (407, "Kentucky"),
       (415, "Tennessee"), (424, "Alabama"), (428, "Mississippi"), (432, "Arkansas"), (439, "Louisiana"), (448, "Oklahoma"), (467, "Texas"), (477, "Minnesota"),
       (485, "Iowa"), (500, "Missouri"), (502, "North Dakota"), (504, "South Dakota"), (508, "Nebraska"), (515, "Kansas"), (517, "Montana"), (519, "Idaho"),
       (520, "Wyoming"), (524, "Colorado"), (525, "New Mexico"), (527, "Arizona"), (529, "Utah"), (530, "Nevada"), (539, "Washington State"), (544, "Oregon"),
       (573, "California"), (574, "Alaska"), (576, "Hawaii"), (579, "Washington, D.C."), (580, "the Virgin Islands or Puerto Rico"), (584, "Puerto Rico"),
       (585, "New Mexico"), (586, "Guam, Samoa or the Philippines"), (588, "Mississippi"), (595, "Florida"), (599, "Puerto Rico"), (601, "Arizona"), (626, "California"),
       (645, "Texas"), (647, "Utah"), (649, "New Mexico"), (653, "Colorado"), (658, "South Carolina"), (665, "Louisiana"), (666, ""), (675, "Georgia"), (679, "Arkansas"),
       (680, "Nevada"), (690, "North Carolina"), (699, "Virginia"), (728, "the railroad board"), (733, "immigration, on arrival"), (749, ""), (751, "Hawaii"),
       (755, "Mississippi"), (763, "Tennessee"), (765, "Arizona"), (772, "Florida"))
VERHOEFF_D = ("0123456789", "1234067895", "2340178956", "3401289567", "4012395678", "5987604321", "6598710432", "7659821043", "8765932104", "9876543210")
VERHOEFF_P = ("0123456789", "1576283094", "5803796142", "8916043527", "9453126870", "4286573901", "2793806415", "7046913258")
CF_ODD = dict(zip("0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ", (1, 0, 5, 7, 9, 13, 15, 17, 19, 21, 1, 0, 5, 7, 9, 13, 15, 17, 19, 21, 2, 4, 18, 20, 11, 3, 6, 8, 12, 14, 16, 10, 22,
                                                        25, 24, 23)))


def born_on(y: int, m: int, d: int) -> str | None:
    try:
        day = dt.date(y, m, d)
    except ValueError:
        return None
    return day.isoformat() if 1880 < y and day <= dt.date.today() else None


def two_digit(y: int, m: int, d: int) -> str | None:
    """A birth date with a two-digit year: the latest one that isn't in the future."""
    return born_on(2000 + y, m, d) or born_on(1900 + y, m, d)


def weighted(digits: str, weights) -> int:
    return sum(int(a) * b for a, b in zip(digits, weights))


def luhn(digits: str) -> bool:
    total = 0
    for i, c in enumerate(reversed(digits)):
        n = int(c) * (1 + i % 2)
        total += n - 9 if n > 9 else n
    return total % 10 == 0


def verhoeff(digits: str) -> bool:
    c = 0
    for i, x in enumerate(reversed(digits)):
        c = int(VERHOEFF_D[c][int(VERHOEFF_P[i % 8][int(x)])])
    return c == 0


def mw(male) -> str:
    return "male" if male else "female"


def day_of_year(year: int, day: int) -> str | None:
    """Sri Lanka counts every year as if it had 29 February."""
    if not 1 <= day <= 366:
        return None
    d = dt.date(2000, 1, 1) + dt.timedelta(days=day - 1)
    return born_on(year, d.month, d.day)


def world_readings(value: str) -> list[dict]:
    v = " ".join(value.strip().upper().split())
    n, t, out = re.sub(r"\D", "", v), re.sub(r"[\s.\-/]", "", v), []
    digits_only = bool(re.fullmatch(r"[\d\s.\-/()]+", v))

    def add(cc, kind, born=None, sex="", place="", checked=True, what="person", plain=False, note=""):
        out.append({"country": cc, "type": kind, "born": born, "sex": sex, "place": place, "checked": checked, "what": what, "plain": plain, "note": note})

    def shape(pattern) -> bool:
        return bool(re.fullmatch(pattern, v))

    # ---- numbers with letters in them give themselves away
    if re.fullmatch(r"\d{17}[\dX]", t) and t[:2] in CHINA and "10X98765432"[weighted(t, (7, 9, 10, 5, 8, 4, 2, 1, 6, 3, 7, 9, 10, 5, 8, 4, 2)) % 11] == t[17]:
        if b := born_on(int(t[6:10]), int(t[10:12]), int(t[12:14])):
            add("CN", "resident identity number", b, mw(int(t[16]) % 2), CHINA[t[:2]], plain=True)
    if re.fullmatch(r"[A-Z][1289]\d{8}", t):
        a = TAIWAN_VALUE[t[0]]
        if (a // 10 + a % 10 * 9 + weighted(t[1:], (8, 7, 6, 5, 4, 3, 2, 1, 1))) % 10 == 0:
            add("TW", "identity number" if t[1] in "12" else "resident certificate", None, mw(t[1] in "18"), TAIWAN[t[0]], plain=value.strip().isupper())
    if m := re.fullmatch(r"([A-Z]{1,2})(\d{6})\(?([\dA])\)?", v.replace(" ", "")):
        head = [36, ord(m[1]) - 55] if len(m[1]) == 1 else [ord(x) - 55 for x in m[1]]
        total = sum(a * w for a, w in zip([*head, *map(int, m[2]), 10 if m[3] == "A" else int(m[3])], range(9, 0, -1)))
        if total % 11 == 0:
            add("HK", "identity card", plain="(" in v)
    if re.fullmatch(r"[A-Z]{3}[PCHFATBLJG][A-Z]\d{4}[A-Z]", t) and "." not in v:
        person = t[3] == "P"
        add("IN", "tax number (PAN)", checked=False, what="person" if person else "company", plain=value.strip().isupper(),
            note=f"issued to {PAN[t[3]]}; " + (f"the family name begins with {t[4]}" if person else f"the name begins with {t[4]}"))
    if re.fullmatch(r"[A-Z]{6}[\dL-NP-V]{2}[A-EHLMPRST][\dL-NP-V]{2}[A-Z][\dL-NP-V]{3}[A-Z]", t):
        total = sum(CF_ODD[c] if i % 2 == 0 else (int(c) if c.isdigit() else ord(c) - 65) for i, c in enumerate(t[:15]))
        if chr(65 + total % 26) == t[15]:
            def num(s):                                        # two people with the same code: digits become letters
                return int("".join(c if c.isdigit() else str("LMNPQRSTUV".index(c)) for c in s))
            day, place = num(t[9:11]), t[11] + f"{num(t[12:15]):03}"
            if b := two_digit(num(t[6:8]), "ABCDEHLMPRST".index(t[8]) + 1, day - 40 if day > 40 else day):
                add("IT", "codice fiscale", b, mw(day <= 40), ITALY_ABROAD.get(place, "abroad") if place[0] == "Z" else "Italy", plain=True,
                    note=f"family name {t[:3]}, first name {t[3:6]} by their consonants; birthplace code {place}")
    if re.fullmatch(r"[A-Z][AEIOUX][A-Z]{2}\d{6}[HMX][A-Z]{2}[B-DF-HJ-NP-TV-Z]{3}[A-Z\d]\d", t) and t[11:13] in MEXICO:
        if (10 - sum("0123456789ABCDEFGHIJKLMNÑOPQRSTUVWXYZ".index(c) * (18 - i) for i, c in enumerate(t[:17])) % 10) % 10 == int(t[17]):
            if b := born_on((1900 if t[16].isdigit() else 2000) + int(t[4:6]), int(t[6:8]), int(t[8:10])):
                add("MX", "CURP", b, {"H": "male", "M": "female"}.get(t[10], ""), MEXICO[t[11:13]], plain=True, note=f"initials {t[:4]}")
    if re.fullmatch(r"\d{8}[A-Z]", t) and "TRWAGMYFPDXBNJZSQVHLCKE"[int(t[:8]) % 23] == t[8]:
        add("ES", "DNI", plain=True, note="a Spanish citizen")
    if re.fullmatch(r"[XYZ]\d{7}[A-Z]", t) and "TRWAGMYFPDXBNJZSQVHLCKE"[int(str("XYZ".index(t[0])) + t[1:8]) % 23] == t[8]:
        add("ES", "NIE", plain=True, note="a foreigner registered in Spain")
    if re.fullmatch(r"[A-Z]{1,5}9{0,4}\d[0156]\d[0-3]\d\d[A-Z][A-Z9]\d[A-Z]{2}", t) and len(t) == 16:
        month = int(t[6:8])
        if b := next((x for c in (2000, 1900) if (x := born_on(c + int(t[5]) * 10 + int(t[10]), month % 50, int(t[8:10]))) and int(x[:4]) <= dt.date.today().year - 15), None):
            add("GB", "driving licence", b, mw(month < 50), checked=False, plain=True, note=f"family name begins with {t[:5].rstrip('9')}, initials {t[11:13].rstrip('9')}")
    if re.fullmatch(r"(?!BG|GB|KN|NK|NT|TN|ZZ)[A-CEGHJ-PR-TW-Z][A-CEGHJ-NPR-TW-Z]\d{6}[A-D]", t):
        add("GB", "National Insurance number", checked=False, plain=True)
    if re.fullmatch(r"\d{9}[VX]", t):
        day = int(t[2:5])
        if b := day_of_year(1900 + int(t[:2]), day - 500 if day > 500 else day):
            add("LK", "identity card", b, mw(day < 500), checked=False, plain=True)
    if re.fullmatch(r"\d{7,8}K", t) or digits_only and re.fullmatch(r"\d{1,2}\.?\d{3}\.?\d{3}-\d", v):
        c = 11 - sum(int(x) * (2 + i % 6) for i, x in enumerate(reversed(t[:-1]))) % 11
        if {11: "0", 10: "K"}.get(c, str(c)) == t[-1]:
            firm = int(t[:-1]) >= 50_000_000
            add("CL", "RUT", what="company" if firm else "person", plain="-" in v, note="" if firm else "a person (companies begin at 50 million)")
    if not digits_only:
        if m := re.fullmatch(r"([1-4])(\d\d)(\d\d)(2[AB])(\d{3})(\d{3})(\d\d)", t):
            _french(t, add, m)
        return out

    # ---- numbers of digits alone
    if len(n) == 15 and n[0] in "12" and (m := re.fullmatch(r"([12])(\d\d)(\d\d)(\d\d)(\d{3})(\d{3})(\d\d)", n)):
        _french(n, add, m)
    if shape(r"\d{6}-?\d{7}") and n[6] in "12345678":
        if b := born_on((1900 if n[6] in "1256" else 2000) + int(n[:2]), int(n[2:4]), int(n[4:6])):
            ok = (11 - weighted(n, (2, 3, 4, 5, 6, 7, 8, 9, 2, 3, 4, 5)) % 11) % 10 == int(n[12])
            if ok or "-" in v:
                add("KR", "resident registration number", b, mw(int(n[6]) % 2), checked=ok, plain="-" in v,
                    note=("a foreign resident" if n[6] in "5678" else "") or ("" if ok else "numbers given since 2020 have no check digit"))
    if shape(r"\d{6}-?\d\d-?\d{4}") and n[6:8] in MALAYSIA or shape(r"\d{6}-\d\d-\d{4}"):
        if b := two_digit(int(n[:2]), int(n[2:4]), int(n[4:6])):
            add("MY", "identity card (MyKad)", b, mw(int(n[11]) % 2), MALAYSIA.get(n[6:8], "abroad"), checked=False, plain=shape(r"\d{6}-\d\d-\d{4}"))
    if len(n) == 16 and n[:2] in INDONESIA and not (luhn(n) and n[0] in "3456"):              # a payment card also has sixteen digits
        day = int(n[6:8])
        if b := two_digit(int(n[10:12]), int(n[8:10]), day - 40 if day > 40 else day):
            add("ID", "identity number (NIK)", b, mw(day <= 40), INDONESIA[n[:2]], checked=False, plain=True, note="the place is where it was first issued")
    if len(n) == 13 and luhn(n) and n[10] in "012":
        if b := two_digit(int(n[:2]), int(n[2:4]), int(n[4:6])):
            add("ZA", "identity number", b, mw(int(n[6:10]) >= 5000), plain=True, note={"0": "a citizen", "1": "a permanent resident", "2": "a refugee"}[n[10]])
    if len(n) == 13 and n[0] != "0":
        s = weighted(n, (2, 7, 9, 1, 4, 6, 3, 5, 8, 2, 7, 9)) % 11
        c = {"1": 1900, "2": 1900, "3": 1800, "4": 1800, "5": 2000, "6": 2000}.get(n[0])
        if (1 if s == 10 else s) == int(n[12]) and n[7:9] in ROMANIA:
            if b := born_on(c + int(n[1:3]), int(n[3:5]), int(n[5:7])) if c else two_digit(int(n[1:3]), int(n[3:5]), int(n[5:7])):
                add("RO", "CNP", b, mw(int(n[0]) % 2) if n[0] != "9" else "", ROMANIA[n[7:9]], plain=True, note="" if c else "a foreign resident")
    if len(n) == 13:
        c, yyy = 11 - weighted(n, (7, 6, 5, 4, 3, 2, 7, 6, 5, 4, 3, 2)) % 11, int(n[4:7])
        if (0 if c > 9 else c) == int(n[12]) and (b := born_on((2000 if yyy < 800 else 1000) + yyy, int(n[2:4]), int(n[:2]))):
            add("YU", "JMBG (former Yugoslavia)", b, mw(int(n[9:12]) < 500), YUGOSLAVIA.get(n[7], ""), plain=True)
        if n[0] in "12345678" and (11 - weighted(n, range(13, 1, -1)) % 11) % 10 == int(n[12]) and (shape(r"\d-\d{4}-\d{5}-\d\d-\d") or v == n):
            add("TH", "identity number", plain=shape(r"\d-\d{4}-\d{5}-\d\d-\d"),
                note={"1": "a citizen born since 1984", "2": "a citizen whose birth was registered late", "3": "a citizen registered before June 1984",
                      "5": "a citizen added to the register later", "6": "a temporary resident", "7": "a child of temporary residents",
                      "8": "a permanent resident or naturalised"}.get(n[0], ""))
        if shape(r"\d{5}-\d{7}-\d") and n[0] in PAKISTAN:
            add("PK", "identity card (CNIC)", None, mw(int(n[12]) % 2), PAKISTAN[n[0]], checked=False, plain=True)
    if len(n) == 14 and n[0] in "23" and n[7:9] in EGYPT and "/" not in v:
        if b := born_on(1700 + 100 * int(n[0]) + int(n[1:3]), int(n[3:5]), int(n[5:7])):
            add("EG", "national number", b, mw(int(n[12]) % 2), EGYPT[n[7:9]], checked=False, plain=True)
    if len(n) == 14 and len(set(n)) > 1:
        a = weighted(n, (5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2)) % 11
        a = 0 if a < 2 else 11 - a
        b2 = weighted(n, (6, 5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2)) % 11
        if n[12:] == f"{a}{0 if b2 < 2 else 11 - b2}":
            add("BR", "company number (CNPJ)", what="company", plain=True)
    if len(n) == 11 and len(set(n)) > 1:
        a = weighted(n, range(10, 1, -1)) * 10 % 11 % 10
        if n[9:] == f"{a}{weighted(n, range(11, 1, -1)) * 10 % 11 % 10}":
            add("BR", "CPF", place=BRAZIL[n[8]], plain=shape(r"\d{3}\.\d{3}\.\d{3}-\d\d"))
        c = 11 - weighted(n, (5, 4, 3, 2, 7, 6, 5, 4, 3, 2)) % 11
        if n[:2] in ("20", "23", "24", "27", "30", "33", "34") and {11: 0}.get(c, c) == int(n[10]):
            firm = n[0] == "3"
            add("AR", "CUIT", None, {"20": "male", "27": "female"}.get(n[:2], ""), what="company" if firm else "person", plain=shape(r"\d\d-\d{8}-\d"),
                note="" if firm else f"identity card number {int(n[2:10])}")
        odd, even = sum(int(x) for x in n[0:9:2]), sum(int(x) for x in n[1:8:2])
        if n[0] != "0" and (odd * 7 - even) % 10 == int(n[9]) and sum(map(int, n[:10])) % 10 == int(n[10]):
            add("TR", "identity number", note="a foreign resident" if n[:2] == "99" else "")
        for c, head in ((2000, "2"), (1900, "")):
            if 97 - int(head + n[:9]) % 97 == int(n[9:]):
                month = int(n[2:4])
                if b := born_on(c + int(n[:2]), month % 20, int(n[4:6])):
                    add("BE", "national register number", b, mw(int(n[6:9]) % 2), plain=shape(r"\d\d\.\d\d\.\d\d-\d{3}\.\d\d"))
                break
    if shape(r"\d{6}/\d{3,4}"):
        month, year = int(n[2:4]), int(n[:2])
        woman = month > 50
        month = (month - 50 if woman else month)
        month = month - 20 if month > 20 else month
        ok = len(n) == 10 and (int(n) % 11 == 0 or int(n[:9]) % 11 == 10 and n[9] == "0")
        if ok or len(n) == 9 and year < 54:
            if b := born_on((2000 if len(n) == 10 and year < 54 else 1900) + year, month, int(n[4:6])):
                add("CZ", "birth number (Czechia or Slovakia)", b, mw(not woman), checked=ok, plain=True)
    if len(n) == 12:
        c = {"1": 1800, "2": 1800, "3": 1900, "4": 1900, "5": 2000, "6": 2000}.get(n[6])
        s = weighted(n, range(1, 12)) % 11
        s = weighted(n, (3, 4, 5, 6, 7, 8, 9, 10, 11, 1, 2)) % 11 if s == 10 else s
        if c and s == int(n[11]) and v == n and (b := born_on(c + int(n[:2]), int(n[2:4]), int(n[4:6]))):
            add("KZ", "IIN", b, mw(int(n[6]) % 2), plain=True)
        if n[0] in "23" and 11 - weighted(n, (2, 1, 6, 3, 7, 9, 10, 5, 8, 4, 2)) % 11 == int(n[11]) and v == n:
            if b := born_on(1700 + 100 * int(n[0]) + int(n[1:3]), int(n[3:5]), int(n[5:7])):
                add("KW", "civil number", b)
        if n[:3] in VIETNAM and n[3] in "0123" and v == n:
            add("VN", "identity number", str(1900 + 100 * (int(n[3]) // 2) + int(n[4:6])), mw(int(n[3]) % 2 == 0), VIETNAM[n[:3]], checked=False)
        if n[0] not in "01" and verhoeff(n) and (v == n or shape(r"\d{4}[ -]\d{4}[ -]\d{4}")):
            add("IN", "Aadhaar number", plain=v != n)
        if re.fullmatch(r"(19|20)\d\d\d{8}", n) and v == n:
            day = int(n[4:7])
            if b := day_of_year(int(n[:4]), day - 500 if day > 500 else day):
                add("LK", "identity card", b, mw(day < 500), checked=False)
    if len(n) == 10 and v == n:
        month = int(n[2:4])
        if weighted(n, (2, 4, 8, 5, 10, 9, 7, 3, 6)) % 11 % 10 == int(n[9]):
            c, month = (2000, month - 40) if month > 40 else (1800, month - 20) if month > 20 else (1900, month)
            if b := born_on(c + int(n[:2]), month, int(n[4:6])):
                add("BG", "EGN", b, mw(int(n[8]) % 2 == 0))
        if weighted(n, (-1, 5, 7, 9, 4, 6, 10, 5, 7)) % 11 % 10 == int(n[9]):
            day = dt.date(1899, 12, 31) + dt.timedelta(days=int(n[:5]))
            if 1905 < day.year <= dt.date.today().year and day <= dt.date.today():
                add("UA", "tax number (RNOKPP)", day.isoformat(), mw(int(n[8]) % 2))
    if shape(r"\d{3}-\d\d-\d{4}") and n[:3] not in ("000", "666") and n[0] != "9" and n[3:5] != "00" and n[5:] != "0000":
        state = next((s for top, s in SSN if int(n[:3]) <= top), "")
        add("US", "social security number", place=state, checked=False, plain=True, note="the state holds for numbers given before June 2011")
    if shape(r"\d{3}[- ]\d{3}[- ]\d{3}") and n[0] != "0" and luhn(n):
        add("CA", "social insurance number", place=CANADA[n[0]], plain="-" in v)
    if len(n) == 15 and n[:3] == "784" and luhn(n) and 1900 < int(n[3:7]) <= dt.date.today().year:
        add("AE", "Emirates ID", n[3:7], plain=True)
    return out


def _french(n: str, add, m) -> None:
    number = int(n[:13].replace("2A", "19").replace("2B", "18"))
    if 97 - number % 97 != int(n[13:]):
        return
    month, place = int(m[3]), m[4]
    year = int(m[2])
    year += 2000 if 2000 + year <= dt.date.today().year else 1900
    add("FR", "social security number (NIR)", f"{year}-{month:02}" if 1 <= month <= 12 else str(year), mw(n[0] == "1"),
        "abroad" if place == "99" else "overseas France" if place in ("97", "98") else f"France, department {place}", plain=True)
