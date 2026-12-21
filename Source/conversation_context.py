"""Resolve short follow-ups against the locally retained conversation."""

import re

from chat_links import link_spans
from inventory_search import match_score, normalize


SESSION_HISTORY_MESSAGES = 128
REQUEST_HISTORY_MESSAGES = 8
SUBJECT_KINDS = {"inventory", "ware", "shipmodel", "ownship", "npc"}
TOPIC = re.compile(r"руд[ауеыой]|кремни|шахтер|майнер|добыч|газ|верф|корабл|флот|рын|торг|новост|дипломат|мисси|задани|крафт|рецепт|баланс")
FOLLOWUP = re.compile(r"^\s*(а|и|тогда)\b|\b(его|ее|их|этого|этой|этих|этот|эту|эти|там|туда|у него|у нее|у них|тот же|то же)\b")
COMMON_WORDS = set("где найти купить взять достать посмотреть посмотри скажи какой какие сколько почему можно надо нужно мне меня "
                   "этого этот этой этих какие такой такие item предмет купить сейчас когда корабль корабли станция миссия".split())


def followup_query(question, history, targets, catalog=()):
    """Use a preceding question for local searches when the new one lacks its subject."""
    history = list(history)
    query = normalize(question)
    named = {kind for _, _, kind, _, _ in link_spans(question, targets)}
    if named & SUBJECT_KINDS or any(match_score(item, question, False) for item in catalog):
        return question, None
    explicit_topic = TOPIC.search(query)
    short_question = len(query.split()) <= 5 and re.match(r"(?:где|куда|сколько|когда|почему|можно)\b", query)
    if not (FOLLOWUP.search(query) or short_question and not explicit_topic):
        return question, None
    if explicit_topic and not re.search(r"\b(его|ее|их|этого|этой|этих|этот|эти|там|туда|у него|у нее)\b", query):
        return question, None

    for pair in reversed(list(zip(history[::2], history[1::2]))):
        previous = pair[0]["content"]
        normalized = normalize(previous)
        if (TOPIC.search(normalized) or any(kind in SUBJECT_KINDS for _, _, kind, _, _ in link_spans(previous, targets))
                or any(match_score(item, previous, False) for item in catalog)
                or not FOLLOWUP.search(normalized) and len(normalized.split()) > 4):
            return f"{previous}\n{question}", pair
    return question, None


def request_history(question, history, reference=None):
    """Send at most four exchanges, substituting a relevant older exchange if useful."""
    history = list(history)
    pairs = list(zip(history[::2], history[1::2]))
    recent = pairs[-(REQUEST_HISTORY_MESSAGES // 2):]
    older = pairs[:-(REQUEST_HISTORY_MESSAGES // 2)]
    if reference and pairs and reference != pairs[-1]:
        # A chain of short follow-ups may refer to a question older than the
        # last exchange. Keep that reference and the latest exchange together.
        recent = [reference, pairs[-1]]
    elif older:
        words = {word for word in normalize(question).split() if len(word) >= 4 and word not in COMMON_WORDS}
        scored = []
        for pair in older:
            previous_words = set(normalize(pair[0]["content"] + " " + pair[1]["content"]).split())
            matches = words & previous_words
            if len(matches) >= 2 or any(len(word) >= 7 for word in matches):
                scored.append((sum(map(len, matches)), pair))
        if scored:
            recent = [max(scored, key=lambda match: match[0])[1], *recent[1:]]
    return [message for pair in recent for message in pair]
