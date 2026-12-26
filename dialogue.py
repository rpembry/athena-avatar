"""Choose exactly one speaker for an utterance. Never starts a reply or saves state."""

from __future__ import annotations

import random
import re
import unicodedata

VOICES = (
    "alloy",
    "ash",
    "ballad",
    "coral",
    "echo",
    "sage",
    "shimmer",
    "verse",
    "marin",
    "cedar",
)
VOICE_DEFAULTS = {"voice1": "cedar", "voice2": "marin"}


def _words(text):
    words = re.findall(r"[^\W_]+", unicodedata.normalize("NFKC", text).casefold())
    # Speech recognizers may spell out the default labels "Model 1" and "Model 2".
    for i in range(1, len(words)):
        if words[i - 1] in {"model", "speaker"}:
            words[i] = {"one": "1", "two": "2"}.get(words[i], words[i])
    return tuple(words)


def _addressed(label, phrase, tail):
    """Prefer direct address over a mere reference to the other person."""
    if not label:
        return False
    end = len(label)
    if tail == label or (
        phrase[-end:] == label
        and phrase[:-end][-2:]
        in {
            ("you", "think"),
            ("you", "say"),
            ("your", "take"),
            ("you", "agree"),
            ("you", "suggest"),
            ("your", "opinion"),
            ("you", "prefer"),
            ("you", "recommend"),
        }
    ):
        return True
    for prefix in (
        (),
        ("hey",),
        ("hello",),
        ("hi",),
        ("well",),
        ("okay",),
        ("ok",),
        ("please",),
        ("thanks",),
        ("thank", "you"),
        ("how", "about", "you"),
        ("what", "about", "you"),
        ("over", "to"),
        ("your", "turn"),
        ("you", "first"),
        ("let",),
        ("please", "let"),
        ("i", "want", "to", "hear", "from"),
        ("can",),
        ("could",),
        ("will",),
        ("would",),
    ):
        pos = len(prefix) + end
        if phrase[:pos] != prefix + label:
            continue
        after = phrase[pos : pos + 1]
        if prefix[:1] in {("can",), ("could",), ("will",), ("would",)}:
            return after in {("answer",), ("reply",), ("respond",), ("speak",), ("go",)}
        # Exclude possessives and common third-person statements about a cast member.
        if not prefix and after in {
            ("s",),
            ("said",),
            ("thinks",),
            ("told",),
            ("was",),
        }:
            return False
        return True
    return False


def pick(names, text, previous, streak, *, random_value=None):
    """Return the zero-based index of the speaker for this user turn.

    Pass one or two names, the locally transcribed utterance, and the last
    speaker's zero-based index and consecutive turn count. Use None or -1 for
    a new conversation. A unique direct address overrides balancing. Otherwise
    favor switching 3:1 and switch after two consecutive turns. Supply a number
    in [0, 1] for deterministic tests. The caller owns all state.
    """
    if not isinstance(names, (list, tuple)) or not 1 <= len(names) <= 2:
        raise ValueError("Choose one or two speakers.")
    if len(names) == 1:
        return 0
    labels = [_words(n) if isinstance(n, str) else () for n in names]
    text = text.strip() if isinstance(text, str) else ""
    phrase = _words(text)
    # Recognize a trailing vocative with punctuation, e.g. “What do you think, Sam?”
    parts = re.split(r"[,;:—–]", text)
    tail = _words(parts[-1]) if len(parts) > 1 else ()
    # Full names and unique first names are aliases. Skip aliases that also
    # start someone else's name. “Alex” cannot resolve “Alex” vs “Alex Jones”.
    aliases = [set(filter(bool, (name, name[:1]))) for name in labels]
    hits = set()
    for i, options in enumerate(aliases):
        other = labels[1 - i]
        for label in options:
            if label == other[: len(label)]:
                continue
            if _addressed(label, phrase, tail):
                hits.add(i)
    joint = any(
        phrase[offset : offset + len(label) + 1] == label + ("and",)
        and phrase[offset + len(label) + 1 : offset + len(label) + 2]
        == labels[1 - i][:1]
        for i, options in enumerate(aliases)
        for label in options
        for offset in (0, 1)
    )
    if len(parts) > 1:
        # "Sam, Alex, what next?" addresses both even without "and".
        first, second = _words(parts[0]), _words(parts[1])
        joint = joint or any(
            first in options and second in aliases[1 - i]
            for i, options in enumerate(aliases)
        )
    if len(hits) == 1 and not joint:
        return hits.pop()
    if previous in (0, 1) and streak >= 2:
        return 1 - previous
    draw = random.random() if random_value is None else random_value
    if previous not in (0, 1):
        return 0 if draw < 0.5 else 1
    return 1 - previous if draw < 0.75 else previous
