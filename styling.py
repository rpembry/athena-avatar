"""Local conversational clothing requests. Parsing is never payment authority."""

from __future__ import annotations

import re

from commands import TERMS

_GARMENT = re.compile(
    r"\b(?:"
    + TERMS["outfit"]
    + r"|polo|tank top|jeans|trousers|pants|shorts|skirt|leggings|pullover|raincoat|swimsuit|jersey|windbreaker|overcoat|jump suit|crop top|corset|duster|henley)s?\b"
)
_COLOR = r"(?:(?:light|dark|pale|bright|deep|navy|royal|forest|metallic|neon|hot|pastel|sky|midnight|dusty) )?(?:black|blue|red|green|gold|yellow|white|purple|orange|navy|pink|brown|gray|grey|silver|teal|indigo|maroon|ivory|cream|cobalt|emerald|crimson|scarlet|violet|lavender|coral|burgundy|turquoise|magenta|beige|bronze|copper|charcoal|tan|olive|lime|aqua|plum|peach|rose|golden)"
_FABRIC = r"(?:faux leather|leather|denim|lace|satin|silk|cotton|wool|woolen|linen|velvet|suede|cashmere|mesh|chiffon|polyester|fleece|flannel|tweed|corduroy)"
_PART = r"(?:collar|cuffs?|sleeves?|hem|lapels?|buttons?|lining|pockets?|zipper|neckline|trim|studs?|rhinestones?|sequins?|embroidery|stripes?|pins?|patches?|belt|stitching|hood|fringe|shoulders?)"
_LOCAL = re.compile(
    r"\b(?:(?:keep|do|make|render|run|stay|use)(?: this| that| everything| the job| it| things)? (?:strictly )?(?:local|locally)|local only|no cloud|don t use (?:the )?cloud)\b"
)
_REJECT = re.compile(
    r"\b(?:never|not|don t|would have|could have|should have|imagine|had|was thinking|should i|should we|do n t|didn t|won t|can t|wouldn t|shouldn t|couldn t|wasn t|no longer|forget|cancel|stop|avoid|ignore|if|maybe|might|hypothetically|imagine|pretend|suppose|wonder|why|what|whether|which|yesterday|earlier|already|said|asked|told|think|recommend|suggest|prefer|opinion|cost|would look|looks like|look good|look better)\b"
)
# Mark known names before interpreting grammar. No cast names enter a design.
_PERSON = r"@(?:\d+|\?)"
_OBJECT = r"(?:" + _PERSON + r"|him|her|them|me|us|both|everyone|yourself)"
_COMMAND = r"(?:give|put|dress|fit|wear|switch|change|swap|replace|have|let|try|go with|create|generate|design|draft|make|tailor|sew|order|get|show|see|use|restore|return|remove)"
_POLITE = r"(?:(?:hey|hello|hi|please|actually|just|now|instead|can you|could you|would you|will you|can we|could we|let s|i want to|i would like to|i d like to|i want|i would like|i d like) )*"
_UNRELATED = re.compile(
    r"\b(?:tea|coffee|dinner|lunch|snack|recipe|potato(?:es)?|salad|food|drink|eat|order of|dress code|book jacket|top of|on top|on the top|at the top|sauce|icing|topping|sugar|cream cheese|soup|suit me|suit you|laundry|ironing|email|price|remember|message|send|password|token)\b"
)


def _words(text):
    return " ".join(re.findall(r"[^\W_]+", text.casefold()))


def _marked(text, names):
    aliases = {}
    for i, name in enumerate(names):
        full = _words(name)
        if not full:
            continue
        for alias in (full, full.split()[0], f"speaker {i + 1}", f"model {i + 1}"):
            aliases.setdefault(alias, set()).add(i)
        if i < 2:
            aliases["speaker " + ("one", "two")[i]] = {i}
    if not aliases:
        return text

    def mark(m):
        choices = aliases[m[0]]
        return "@" + (str(next(iter(choices))) if len(choices) == 1 else "?")

    return re.sub(
        r"\b(?:"
        + "|".join(map(re.escape, sorted(aliases, key=len, reverse=True)))
        + r")\b",
        mark,
        text,
    )


def _slot(marked, names, previous):
    if re.search(
        r"\b(?:both|everyone|all of you)\b|@\?|@"
        + r"\d+ (?:and|or) @\d+(?:$| (?!.*\b(?:for|on|onto) @))",
        marked,
    ):
        return None
    # A named recipient wins over an address such as “Sam, give Alex ...”.
    direct = re.findall(
        r"\b(?:give|for|on|onto|to|dress|put|make|have|let|get|fit|change|move|switch) ("
        + _PERSON
        + r")",
        marked,
    )
    subject = re.findall(
        r"("
        + _PERSON
        + r") (?:s |to |should |will )?(?:wear|wearing|needs|put on|in|into)\b",
        marked,
    )
    if (
        not direct
        and not subject
        and re.search(
            r"\b(?:for|on|give|dress|put) (?:him|her|them|me|someone)\b", marked
        )
    ):
        return None
    choices = set(direct or subject or re.findall(_PERSON, marked))
    if choices:
        return int(next(iter(choices))[1:]) if len(choices) == 1 else None
    if len(names) == 1:
        return 0
    return previous if type(previous) is int and 0 <= previous < len(names) else None


def wearer(text, names, previous_slot=None):
    """Resolve a zero-based recipient without inferring gender or speaker order."""
    return _slot(_clean(_marked(_words(text), names)), names, previous_slot)


def _trim(text):
    return re.sub(r"^(?:a |an |the |new |just )+", "", text.strip())


def _clean(text):
    # A frequent transcription spelling. Only normalize the garment word.
    text = re.sub(r"\bstuded\b", "studded", text)
    text = re.sub(r"\b(?:t|tee|tea) ?shirts?\b", "tee", text)
    text = re.sub(
        r"\b(?:(?:but|and) )?(?:keep|leave) "
        + _PERSON
        + r" (?:alone|as is|untouched|unchanged|the same)\b",
        "",
        text,
    )
    return re.sub(
        r"(?: (?:now|please|instead|thanks|too|and|as well))+$",
        "",
        " ".join(_LOCAL.sub("", text).split()),
    )


def _unsafe(text):
    return len(text) > 1200 or any(flag in text for flag in ("@", "://", "data:"))


def request(text, names, previous_slot=None):
    """Return (slot or None, clothing details) or None for non-orders.

    A missing or ambiguous wearer requires clarification for paired scenes.
    """
    if _unsafe(text):
        return None
    raw = _words(text)
    marked = _clean(_marked(raw, names))
    if not marked or _REJECT.search(marked) or _UNRELATED.search(marked):
        return None
    slot = _slot(marked, names, previous_slot)
    if slot is not None and re.search(
        rf"\b(?:keep|leave) @{slot} (?:alone|as is|untouched|unchanged|the same)\b",
        _marked(raw, names),
    ):
        return None
    # Strip an initial address, request verb and the known wearer. Keep all
    # garment attributes on *both* sides of “on <name>”.
    body = re.sub(
        r"^" + _POLITE + r"(?:" + _PERSON + r"(?: and " + _PERSON + r")? )?" + _POLITE,
        "",
        marked,
    )
    if re.fullmatch(
        r"(?:restore|return|go back to|switch back to) (?:.* )?original (?:shirt|clothes|clothing|outfit|photo)(?: for "
        + _PERSON
        + r")?",
        body,
    ):
        return slot, "original outfit"
    command = re.match(r"^" + _COMMAND + r" ", body)
    if command:
        body = body[command.end() :]
    elif not (
        re.search(r"\b(?:for|on|onto) " + _OBJECT + r"(?: |$)", body)
        or re.match(r"^(?:needs|should wear|to wear|wearing|in|into) ", body)
        or re.match(r"^(?:i want|i d like|i would like) ", marked)
        or raw.endswith(" please")
    ):
        return None
    # Unknown recipients must never be copied into a clothing description.
    if (
        command
        and command[0].strip() in {"give", "dress", "put", "get", "make", "fit"}
        and re.match(
            r"^(?!(?:a|an|the|on|her|him|me|us|it|them|both|everyone|yourself) )\w+ (?:a |an |in |into )",
            body,
        )
    ):
        return None
    body = re.sub(r"\b(?:for|on|onto|to) " + _OBJECT + r"(?: s)?(?= |$)", "", body)
    body = " ".join(body.split())
    body = re.sub(r"^(?:" + _OBJECT + r")(?: s)? ", "", body.strip())
    body = re.sub(
        r"^(?:(?:a pair of|needs|us|me|you|him|her|his|their|your|my|this|that|the|a|an|new|to|in|into|on|a new|should|wear|wearing|put on|change|try|see|show|it|up in|clothes for|outfit for) )+",
        "",
        body,
    )
    body = " ".join(body.split())
    if not _GARMENT.search(body) or "@" in body or body.startswith("no "):
        return None
    if re.search(r"\b(?:and|but) " + _COMMAND + r"\b", body):
        return None
    if re.search(
        r"\b(?:or|unless|who|where|when|is|was|were|look|looks|like|likes|asked|has|have|had|change|remove|keep|tell|explain|please|also|how|said|saw|know|did|does|that s|and then|i|you|my|would|could|can|want|favourite|favorite|love|hate|on (?!the |both |each )|for |onto )\b",
        body,
    ):
        return None
    return slot, body


def _attribute(head, value, pattern):
    """Change an explicit attribute in one component, never its neighbours."""
    matches = list(re.finditer(r"\b" + pattern + r"\b", head))
    if len(matches) > 1:
        return None
    if not matches:
        return value + " " + head
    m = matches[0]
    return head[: m.start()] + value + head[m.end() :]


def _join(head, parts):
    return head + (" with " + " and ".join(parts) if parts else "")


def revise(old, text, names):
    """Revise a single pending garment. Return None when the edit is unclear."""
    if not old or _unsafe(text):
        return None
    prompt = _words(text)
    if not prompt or agree(text) or decline(text):
        return None
    if _LOCAL.fullmatch(prompt):
        return old
    prompt = re.sub(
        r"^(?:(?:no (?=make |put |give |change |use |switch |i want |i d like |add |remove |drop |turn |try |go |for )|yes |yeah |yep |but |instead |please |just |wait |could you |can you |would you |actually ))+",
        "",
        prompt,
    )
    # An enthusiastic or negative preamble is not an approval when the
    # same sentence also contains a revision. Keep the design as context.
    prompt = re.sub(
        r"^(?:(?:i (?:like|love) (?:it|that)|that sounds good|sounds good|one (?:small |little )?change|one thing|nah|no|sure) (?:but )?)(?=make |change |keep |use |drop |add |remove |for |try |switch |how about )",
        "",
        prompt,
    )
    proposed = re.fullmatch(
        r"(?:what if we (?:made|make)|how about|what about|let s (?:keep|make)|keep|try|go with) (?:the |a |an )?(.+?)(?: instead)?",
        prompt,
    )
    if proposed:
        detail = proposed[1]
        reverse = re.fullmatch(
            r"(" + _COLOR + "|" + _FABRIC + r") (" + _PART + r")", detail
        )
        if reverse:
            prompt = "make the " + reverse[2] + " " + reverse[1]
        elif re.fullmatch(
            _PART + r" (?:in )?(?:" + _COLOR + "|" + _FABRIC + r")", detail
        ):
            prompt = "make the " + detail.replace(" in ", " ")
        elif _GARMENT.search(detail) and not _REJECT.search(detail):
            prompt = "wear " + detail
    # Process compound changes only when each instruction is independently
    # clear. Reject the whole correction rather than silently dropping a part.
    changes = re.split(
        r" and (?=(?:make|drop|remove|add|switch|replace|change|lose|omit|leave off) )",
        prompt,
    )
    if len(changes) > 1:
        if len(changes) > 4:
            return None
        for change in changes:
            old = revise(old, change, names)
            if not old:
                return None
        return old
    marked = _clean(_marked(prompt, names))
    if _REJECT.search(marked) or _UNRELATED.search(marked):
        return None
    if re.fullmatch(
        r"(?:(?:move|put|give|switch|change|make|use) )?(?:(?:it|that|this|the same one) )?(?:(?:to|for|on|onto) )?@\d+",
        marked,
    ):
        return old
    adjustment = re.sub(r"\b(?:for|on|onto) @\d+\b", "", marked)
    adjustment = " ".join(adjustment.split())
    head, _, modifiers = old.partition(" with ")
    parts = []
    # "Black and white buttons" is a single detail, unlike "buttons and a collar".
    if modifiers:
        for component in modifiers.split(" and "):
            if parts and re.fullmatch(_COLOR, _trim(parts[-1])):
                parts[-1] += " and " + component
            else:
                parts.append(component)
    substitute = re.fullmatch(
        r"(?:replace|swap|change) (?:the )?(.+?) (?:with|for|to) (?:a |an )?(.+)",
        adjustment,
    )
    if substitute:
        original, new = substitute.groups()
        if _GARMENT.fullmatch(original) and _GARMENT.search(new):
            replacement = request("wear " + new, names)
            return replacement[1] if replacement else None
        if "@" not in new and re.fullmatch(r".+ " + _PART, new):
            matched = [i for i, p in enumerate(parts) if _trim(p) == original]
            if len(matched) == 1:
                parts[matched[0]] = _article(new)
                return _join(head, parts)
    removed = re.fullmatch(
        r"(?:drop|remove|lose|omit|without|skip|take off|leave off|no) (?:the )?(.+)",
        adjustment,
    )
    if removed:
        term = removed[1]
        matches = [
            i
            for i, p in enumerate(parts)
            if re.search(r"\b" + re.escape(term) + r"\b", p)
        ]
        if len(matches) == 1:
            index = matches[0]
            if re.fullmatch(_COLOR + "|" + _FABRIC, term):
                # “Remove the purple” need not remove the entire collar.
                part = parts[index]
                reduced = " ".join(
                    re.sub(r"\b" + re.escape(term) + r"\b", "", _trim(part)).split()
                )
                if not reduced or " and " in part:
                    return None
                parts[index] = (
                    _article(reduced) if part.startswith(("a ", "an ")) else reduced
                )
                return _join(head, parts)
            parts.pop(index)
            return _join(head, parts)
        if term in ("studs", "studding"):
            term = "studded"
        if not matches and not _GARMENT.search(term) and head.split().count(term) == 1:
            return _join(" ".join(word for word in head.split() if word != term), parts)
        return None
    attr = re.fullmatch(
        r"(?:change |make |switch |turn |use )?(?:the |a |an )?("
        + _PART
        + r") (?:colou?r )?(?:(?:to|into) )?("
        + _COLOR
        + r"|"
        + _FABRIC
        + r")",
        adjustment,
    )
    if attr:
        part, value = attr.groups()
        matches = [i for i, p in enumerate(parts) if re.search(r"\b" + part + r"\b", p)]
        if len(matches) > 1:
            return None
        if matches:
            i = matches[0]
            pattern = _COLOR if re.fullmatch(_COLOR, value) else _FABRIC
            replacement = _attribute(_trim(parts[i]), value, pattern)
            if not replacement:
                return None
            parts[i] = (
                _article(replacement)
                if parts[i].startswith(("a ", "an "))
                else replacement
            )
        else:
            parts.append(_article(value + " " + part))
        return _join(head, parts)
    value = re.sub(
        r"^(?:(?:change|make|switch|turn|use|the|it|that|this|to|into|colou?r|in) )+",
        "",
        adjustment,
    )
    # “Make the jacket blue” and “change the leather to black” target
    # the main garment. An accent color belongs to its own phrase.
    main = re.fullmatch(r"(.+?) (?:to )?(" + _COLOR + "|" + _FABRIC + ")", value)
    if (
        main
        and re.search(r"\b" + re.escape(main[1]) + r"\b", head)
        and (_GARMENT.fullmatch(main[1]) or re.fullmatch(_FABRIC, main[1]))
    ):
        value = main[2]
    for pattern in (_COLOR, _FABRIC):
        if re.fullmatch(pattern, value):
            revised = _attribute(head, value, pattern)
            return _join(revised, parts) if revised else None
    if adjustment.startswith(("with ", "add ")):
        addition = adjustment.split(" ", 1)[1]
        if not addition or "@" in addition:
            return None
        parts.append(addition)
        return _join(head, parts)
    replacement = request(prompt, names)
    if replacement:
        return replacement[1]
    if _GARMENT.search(value) and "@" not in value:
        new = request("wear " + value, names)
        return new[1] if new else None
    return None


def _article(details):
    if details.startswith(("a ", "an ", "the ")) or re.search(
        r"\b(?:pants|trousers|jeans|shorts|leggings|clothes|overalls|cuffs|sleeves|rhinestones|studs|buttons|sequins|pockets|lapels|stripes|patches)\b$",
        details,
    ):
        return details
    return ("an " if details[:1].lower() in "aeiou" else "a ") + details


def readback(name, details, speaking_as, *, photo=False, revised=False):
    """Human-facing summary only. Never use this text as a design prompt."""
    owner = "me" if name and _words(name) == _words(speaking_as or "") else name
    head, separator, extras = details.strip(" .").partition(" with ")
    phrase = _article(head)
    phrase = phrase[:1].upper() + phrase[1:]
    if owner:
        phrase += " for " + owner
    if separator:
        phrase += ", with " + extras
    if photo:
        if revised:
            return (
                "Got it. "
                + phrase
                + ". Want me to send our full photo to OpenAI for that one paid edit?"
            )
        return (
            phrase
            + ". I’d send our full photo to OpenAI for one paid edit. Sound good?"
        )
    return phrase + ". It’ll take one paid image. Sound good?"


def agree(text):
    return "?" not in text and bool(
        re.fullmatch(
            r"(?:yes|yep|yeah|sure|absolutely|yes that s right|yes make it|(?:yes |yeah |yep |sure |ok |okay )?(?:go ahead|do it|go for it|let s do it|sounds good)|that s right|that sounds good|confirm|go ahead and do it)(?: please)?",
            _words(text),
        )
    )


def decline(text):
    return bool(
        re.fullmatch(
            r"(?:no|no thanks|no thank you|nope|nah|no let s skip it|let s pass|no i m good|no i m good thanks|don t|do not|never mind|nevermind|cancel|stop|discard|dismiss|forget it|skip it|no don t|no cancel|not now|hold off|let s skip it)(?: (?:it|that|this|the|draft|design|order|image|please))*",
            _words(text),
        )
    )
