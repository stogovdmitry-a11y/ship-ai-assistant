"""Approximate English pronunciation for Russian-only local speech synthesis.

This changes only what is read aloud. The original game names remain in the UI.
CMUdict, when installed, improves English dictionary words; fallback rules are offline.
"""

from __future__ import annotations

from functools import lru_cache
import re


# X4 names, common ship variants and gameplay terms. Proper names do not always
# follow ordinary English spelling, so keep a small editable pronunciation lexicon.
PRONUNCIATIONS = {
    "meera": "Мира", "cente": "Сенте", "argon": "Аргон", "boron": "Борон",
    "teladi": "Телади", "paranid": "Паранид", "split": "Сплит", "terran": "Терран",
    "xenon": "Ксенон", "khaak": "Кхаак", "terran protectorate": "Терран Протекторат",
    "federation": "Федерейшн", "friend": "Френд", "promotion": "Промоушн",
    "vanguard": "Вэнгард", "sentinel": "Сентинэл", "elite": "Элит", "nova": "Нова",
    "discoverer": "Дискаверер", "mercury": "Меркьюри", "nemesis": "Немезис",
    "cerberus": "Церберус", "odysseus": "Одиссей", "behemoth": "Бихимот",
    "osprey": "Оспрей", "raptor": "Раптор", "asgard": "Асгард", "syn": "Син",
    "katana": "Катана", "balaur": "Балаур", "chimera": "Химера", "dragon": "Дрэгон",
    "captain": "Кэптин", "acquire": "Эквайр", "representative": "Репрезентатив",
    "headquarters": "Хедквортерз", "mission": "Мишн", "sector": "Сектор",
    "wharf": "Уорф", "shipyard": "Шипъярд", "station": "Стейшн", "miner": "Майнер",
    "trader": "Трейдер", "trade": "Трейд", "gate": "Гейт", "jump": "Джамп",
    "of": "ов", "the": "зэ", "a": "э", "and": "энд", "to": "ту", "with": "уиз",
    "black": "Блэк", "hole": "Хоул", "sun": "Сан", "grand": "Грэнд", "exchange": "Эксчейндж",
    "holy": "Хоули", "vision": "Вижн", "silent": "Сайленд", "witness": "Уитнес",
}
LETTERS = dict(zip("ABCDEFGHIJKLMNOPQRSTUVWXYZ", (
    "эй", "би", "си", "ди", "и", "эф", "джи", "эйч", "ай", "джей", "кей", "эл", "эм", "эн", "оу",
    "пи", "кью", "ар", "эс", "ти", "ю", "ви", "дабл ю", "икс", "уай", "зэд")))
ROMAN = {"II": "два", "III": "три", "IV": "четыре", "VI": "шесть", "VII": "семь", "VIII": "восемь", "IX": "девять"}

# Silero's Russian model can omit digits altogether. Expand numeric values
# before synthesis, including the units used in telemetry and alerts.
ONES = ("ноль", "один", "два", "три", "четыре", "пять", "шесть", "семь", "восемь", "девять")
TEENS = ("десять", "одиннадцать", "двенадцать", "тринадцать", "четырнадцать", "пятнадцать",
         "шестнадцать", "семнадцать", "восемнадцать", "девятнадцать")
TENS = ("", "", "двадцать", "тридцать", "сорок", "пятьдесят", "шестьдесят", "семьдесят", "восемьдесят", "девяносто")
HUNDREDS = ("", "сто", "двести", "триста", "четыреста", "пятьсот", "шестьсот", "семьсот", "восемьсот", "девятьсот")
SCALES = (("тысяча", "тысячи", "тысяч"), ("миллион", "миллиона", "миллионов"),
          ("миллиард", "миллиарда", "миллиардов"), ("триллион", "триллиона", "триллионов"),
          ("квадриллион", "квадриллиона", "квадриллионов"), ("квинтиллион", "квинтиллиона", "квинтиллионов"))
FRACTIONS = (("десятая", "десятых"), ("сотая", "сотых"), ("тысячная", "тысячных"),
             ("десятитысячная", "десятитысячных"), ("стотысячная", "стотысячных"), ("миллионная", "миллионных"))

NUMBER_TOKEN = re.compile(
    r"(?<!\w)(?P<number>[+-]?(?:[0-9]{1,3}(?:[ \u00a0\u202f][0-9]{3})+|[0-9]+)(?:[.,][0-9]+)?)"
    r"(?!\w)(?:[ \u00a0\u202f]*(?P<unit>%|процент(?:ов|а)?\b|кредит(?:ов|а)?\b|кр\.|"
    r"секунд(?:а|ы)?\b|сек\.|минут(?:а|ы)?\b|мин\.|м[³3]\b))?",
    re.IGNORECASE,
)


def noun_form(value: int, forms: tuple[str, str, str]) -> str:
    last = value % 10
    if 11 <= value % 100 <= 14:
        return forms[2]
    if last == 1:
        return forms[0]
    if 2 <= last <= 4:
        return forms[1]
    return forms[2]


def triplet_words(value: int, feminine: bool = False) -> list[str]:
    words = [HUNDREDS[value // 100]] if value >= 100 else []
    remainder = value % 100
    if 10 <= remainder < 20:
        return words + [TEENS[remainder - 10]]
    if remainder >= 20:
        words.append(TENS[remainder // 10])
    unit = remainder % 10
    if unit:
        words.append({1: "одна", 2: "две"}.get(unit, ONES[unit]) if feminine else ONES[unit])
    return words


def integer_words(value: int, feminine: bool = False) -> str:
    if value == 0:
        return ONES[0]
    if value >= 1000 ** (len(SCALES) + 1):
        return " ".join(ONES[int(digit)] for digit in str(value))
    groups = []
    scale = 0
    while value:
        value, group = divmod(value, 1000)
        if group:
            words = triplet_words(group, feminine if scale == 0 else scale == 1)
            if scale:
                words.append(noun_form(group, SCALES[scale - 1]))
            groups.append(" ".join(words))
        scale += 1
    return " ".join(reversed(groups))


def spoken_number_text(text: str) -> str:
    # Keep leading zeros and pronounce the numeric suffix of X4 ship IDs
    # digit by digit. Ordinary standalone quantities use cardinal numbers.
    text = re.sub(r"\b([A-Z]{3})-([0-9]{3})\b",
                  lambda match: match[1] + " " + " ".join(ONES[int(digit)] for digit in match[2]), text)

    def expand(match: re.Match) -> str:
        raw = re.sub(r"[ \u00a0\u202f]", "", match["number"])
        sign = "минус " if raw.startswith("-") else "плюс " if raw.startswith("+") else ""
        whole, _, fraction = raw.lstrip("+-").replace(",", ".").partition(".")
        value = int(whole)
        fraction = fraction.rstrip("0")
        unit = (match["unit"] or "").casefold()
        forms, fractional_form, feminine = None, "", False
        if unit == "%" or unit.startswith("процент"):
            forms, fractional_form = ("процент", "процента", "процентов"), "процента"
        elif unit == "кр." or unit.startswith("кредит"):
            forms, fractional_form = ("кредит", "кредита", "кредитов"), "кредита"
        elif unit.startswith("сек"):
            forms, fractional_form, feminine = ("секунда", "секунды", "секунд"), "секунды", True
        elif unit.startswith("мин"):
            forms, fractional_form, feminine = ("минута", "минуты", "минут"), "минуты", True
        elif unit in ("м³", "м3"):
            forms, fractional_form = ("кубический метр", "кубических метра", "кубических метров"), "кубического метра"

        if fraction:
            if len(fraction) <= len(FRACTIONS):
                numerator = int(fraction)
                denominator = FRACTIONS[len(fraction) - 1]
                fraction_word = noun_form(numerator, (denominator[0], denominator[1], denominator[1]))
                words = (integer_words(value, feminine=True) + " " + noun_form(value, ("целая", "целых", "целых"))
                         + " " + integer_words(numerator, feminine=True) + " " + fraction_word)
            else:
                words = integer_words(value) + " запятая " + " ".join(ONES[int(digit)] for digit in fraction)
            suffix = fractional_form
        else:
            words = integer_words(value, feminine)
            suffix = noun_form(value, forms) if forms else ""
        result = sign + words + (" " + suffix if suffix else "")
        if unit.endswith("."):
            rest = text[match.end():].lstrip()
            if not rest or rest[0].isupper():
                result += "."
        return result

    return NUMBER_TOKEN.sub(expand, text)

ARPABET = {
    "AA": "а", "AE": "э", "AH": "а", "AO": "о", "AW": "ау", "AY": "ай", "EH": "э", "ER": "эр",
    "EY": "эй", "IH": "и", "IY": "и", "OW": "оу", "OY": "ой", "UH": "у", "UW": "у",
    "B": "б", "CH": "ч", "D": "д", "DH": "з", "F": "ф", "G": "г", "HH": "х", "JH": "дж", "K": "к",
    "L": "л", "M": "м", "N": "н", "NG": "нг", "P": "п", "R": "р", "S": "с", "SH": "ш", "T": "т",
    "TH": "т", "V": "в", "W": "у", "Y": "й", "Z": "з", "ZH": "ж",
}


@lru_cache(maxsize=1)
def dictionary():
    try:
        import cmudict
        return cmudict.dict()
    except (ImportError, OSError):
        return {}


# Fallback for invented names and installations without the optional dictionary.
DIGRAPHS = (
    ("tion", "шн"), ("sion", "жн"), ("tch", "ч"), ("igh", "ай"), ("dge", "дж"),
    ("sch", "ш"), ("ch", "ч"), ("sh", "ш"), ("th", "т"), ("ph", "ф"), ("wh", "у"),
    ("ng", "нг"), ("qu", "кв"), ("ck", "к"), ("ee", "и"), ("ea", "и"), ("oo", "у"),
    ("ai", "эй"), ("ay", "эй"), ("ie", "и"), ("ou", "ау"), ("ow", "оу"), ("oi", "ой"),
    ("oy", "ой"), ("au", "о"), ("er", "эр"), ("ir", "ир"), ("ur", "ур"),
)
SINGLE = dict(zip("abcdefghijklmnopqrstuvwxyz", (
    "а", "б", "к", "д", "е", "ф", "г", "х", "и", "дж", "к", "л", "м", "н", "о", "п", "к", "р", "с", "т", "у", "в", "у", "кс", "и", "з")))


def fallback(word: str) -> str:
    if len(word) > 4 and word.endswith("e") and word[-2] not in "aeiouy":
        word = word[:-1]
    result = []
    cursor = 0
    while cursor < len(word):
        for spelling, sound in DIGRAPHS:
            if word.startswith(spelling, cursor):
                result.append(sound)
                cursor += len(spelling)
                break
        else:
            letter = word[cursor]
            following = word[cursor + 1:cursor + 2]
            if letter == "c" and following in ("e", "i", "y"):
                result.append("с")
            elif letter == "g" and following in ("e", "i", "y"):
                result.append("дж")
            else:
                result.append(SINGLE.get(letter, letter))
            cursor += 1
    return "".join(result)


def pronounce_word(word: str) -> str:
    lower = word.lower()
    if lower in PRONUNCIATIONS:
        result = PRONUNCIATIONS[lower]
    elif word in ROMAN:
        return ROMAN[word]
    elif word.isupper() and len(word) <= 5:
        return " ".join(LETTERS[c] for c in word)
    elif lower in dictionary():
        phones = dictionary()[lower][0]
        result = "".join(ARPABET.get(re.sub(r"[012]$", "", p), "") for p in phones) or fallback(lower)
    else:
        result = fallback(lower)
    return result[0].upper() + result[1:] if result and word[0].isupper() else result.lower()


def russian_speech_text(text: str) -> str:
    """Convert Latin runs into speakable Cyrillic, preserving Russian and numbers."""
    # X4 ship IDs include Latin capitals and numeric suffixes; retain the digits.
    return re.sub(r"[A-Za-z]+", lambda match: pronounce_word(match.group()), text)
