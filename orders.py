"""Conversation-scoped wardrobe targeting and single-use design confirmations.

Only user text or locally transcribed user speech can answer a proposal.
A tool may propose a design but cannot authorize one. A saved couple can send its full photo only
after the transfer and cost have been included in the readback. Drafts disappear with their conversation.
"""

from __future__ import annotations

import copy
import re
import secrets
import time

import accounts
import atelier
import commands
import library
import personas
import styling
import tailoring

_CLOTH = re.compile(
    r"\b(?:"
    + commands.TERMS["outfit"]
    + r"|t[ -]?shirts?|tees?|polos?|tank tops?|jeans|trousers|pants|shorts|skirts?|leggings|flannel|denim|pullover|raincoat|swimsuit|jersey)\b",
    re.IGNORECASE,
)
_EDIT = re.compile(
    r"^(?:(?:actually|instead|no|please|wait|yes but|yes|but|ok|okay)\b[, ]*)*(?:make|change|switch|give|put|use|replace|add|remove|try|with|without|keep|new|different|can|could|i (?:want|would|d)|let s|how about|rather|just|on|for|do)\b"
)
_COLORS = r"black|blue|red|green|gold|yellow|white|purple|orange|navy|pink|brown|gray|grey|silver|teal|indigo|maroon|ivory|cream|cobalt|emerald|crimson|scarlet|violet|lavender|coral|burgundy"
_COLOR = re.compile(r"\b(?:" + _COLORS + r")\b", re.IGNORECASE)
_LOCAL = re.compile(
    r"\b(?:(?:keep|do|make|render|run|stay|use)(?: this| that| everything| the job| it| things)? (?:strictly )?(?:local|locally)|local only|no cloud|don t use (?:the )?cloud)\b"
)
_RESTORE = re.compile(
    r"\b(?:original (?:shirt|clothes|clothing|outfit|photo)|as photographed|remove (?:the |their |his |her )?(?:outfit |clothing )?overlay)\b"
)
_NEW = re.compile(
    r"\b(?:design|generate|create|another variation|new design|custom made)\b"
)


def words(value):
    return " ".join(re.findall(r"[^\W_]+", value.casefold()))


def _figure_request(text):
    """A new full-length character may mention clothes, even in a paired scene."""
    if atelier.framing(text) != "full-body":
        return False
    value = words(text)
    if not re.match(
        commands.LEAD + r"(?:create|generate|design|make|draft|give|draw|render|imagine|build|i want|i d like|i would like) ",
        value,
    ):
        return False
    if re.search(r"\b(?:avatar|appearance|character|portrait|photo|image|picture|person|model|figure|new look)\b", value):
        return True
    return not _CLOTH.search(value) and not re.search(
        r"\b(?:scene|background|view|weather|suit|bodysuit|armor|armour)\b", value
    )


def fabric(text):
    text = re.sub(r"\b(?:t|tee|tea)[ -]?shirts?\b", "tee", text)
    text = re.sub(r"\b(?:t|tea)\b(?= (?:for|on) |$)", "tee", text)
    return text


def wearer(text, names, previous=None):
    """Explicit recipient takes precedence over a vocative or speaking turn."""
    if not names:
        return None
    labels = [words(n) for n in names]
    possible = {}
    for i, name in enumerate(labels):
        for alias in (name, name.split()[0]):
            possible.setdefault(alias, set()).add(i)
    ranks = [set(), set(), set()]
    # A full name is more specific than a first name shared by the cast.
    exact = {
        name for name in labels if re.search(r"\b" + re.escape(name) + r"\b", text)
    }
    for alias in list(possible):
        if len(possible[alias]) > 1 and any(n.startswith(alias + " ") for n in exact):
            del possible[alias]
    for name, slots in possible.items():
        for found in re.finditer(r"\b" + re.escape(name) + r"\b", text):
            before, after = text[: found.start()].strip(), text[found.end() :].strip()
            strong = re.search(
                r"\b(?:for|on|onto|give|dress|put|have|get|let|fit|change|make|to)\s*$",
                before,
            )
            subject = re.match(
                r"(?:(?:should|can|will|to|needs to) )?(?:wear|wearing|put on|in|into|s|needs|gets|wants)\b",
                after,
            )
            ranks[0 if strong else 1 if subject else 2].update(slots)
    if (
        not ranks[0]
        and not ranks[1]
        and re.search(
            r"\b(?:for|on|give|dress|put) (?:him|her|them|me|somebody|someone)\b", text
        )
    ):
        return None
    if re.search(r"\b(?:both|everyone|all of you)\b", text):
        return None
    for chosen in ranks:
        if chosen:
            return next(iter(chosen)) if len(chosen) == 1 else None
    if len(names) == 1:
        return 0
    return previous


def spec(text, names):
    # Only clothing terms, never cast metadata or the paired photograph.
    clean = fabric(words(text))
    clean = _LOCAL.sub("", clean)
    for index, name in enumerate(names, 1):
        aliases = (
            words(name),
            words(name).split()[0],
            "speaker " + str(index),
            "model " + str(index),
        )
        for alias in aliases:
            clean = re.sub(
                r"\b(?:(?:for|on|onto|to) )?" + re.escape(alias) + r"(?: s)?\b",
                " ",
                clean,
            )
    clean = " ".join(clean.split())
    clean = re.sub(
        r"^(?:(?:hi|hey|hello|and|actually|can|could|would|will|you|please|we|i|us|me|him|her|them|his|their|your|own|my|this|that|a|an|the|new|just|no|yes|but|instead|give|put|on|make|create|design|generate|change|to|into|in|want|d|like|needs|wear|wearing|switch|dress|have|get|let|try|use|order|outfit for|it|for|should|s|see|show|could|would|replace|go with|how about|look|looking|a pair of)\b\s*)+",
        "",
        clean,
    )
    return re.sub(
        r"(?:\s+(?:thanks|please|instead|and|for|on|to|now|him|her|them|too))+$",
        "",
        clean,
    ).strip()


def _updated(old, new):
    if _CLOTH.search(new) or _RESTORE.search(new):
        return new
    if not new:
        return old
    if _COLOR.fullmatch(new):
        return _COLOR.sub(new, old, count=1) if _COLOR.search(old) else new + " " + old
    if new.startswith(("add ", "with ", "without ", "remove ")):
        return old + ", " + new
    return old + ", " + new


def _match(description):
    choices = []
    for row in library.photos():
        if row["type"] != "outfit" or row["status"] != "ready":
            continue
        name = re.sub(r"^Avatar outfit · ", "", row["name"], flags=re.IGNORECASE)
        if fabric(words(name)) == fabric(words(description)):
            choices.append(row)
    return choices


def _notice(note):
    return {"action": "info", "note": note}


class Orders:
    def __init__(self):
        self.reset()

    def reset(self):
        self.pending = None
        self.ticket = None
        self.last = None

    def consume(self, data):
        t = self.ticket
        if not t or t[0] < time.monotonic() or not accounts.current().paid:
            return False
        if t[1] != accounts.current() or data != t[2]:
            return False
        self.ticket = None
        return True

    def scope(self, s):
        return (
            accounts.current(),
            personas.generation(),
            copy.deepcopy(getattr(s, "pair", None)),
            copy.deepcopy(s.ensemble) if s.ensemble else (s.persona, s.profile),
        )

    def propose(
        self,
        s,
        kind,
        description,
        slot=None,
        *,
        local=False,
        force=False,
        source=None,
        revised=False,
    ):
        self.pending = self.ticket = None
        names = [p["name"] for p in s.ensemble["slots"]] if s.ensemble else []
        paired = kind == "outfit" and bool(names)
        if atelier.SENSITIVE.search(description) or "@" in description:
            return _notice("Please leave out personal details, links and codes.")
        if paired and slot is None:
            note = "Who should wear it, " + " or ".join(names) + "?"
            return self.offer(
                s, "which", kind, description, None, "", note, local, force, source
            )
        target = ""
        if kind == "outfit":
            if paired:
                identity = s.ensemble["slots"][slot].get("persona", "main")
                if not personas.get(identity)["changes"]:
                    return _notice("Outfit changes are disabled for that avatar.")
                target = names[slot]
            else:
                target = s.persona_name or (
                    personas.get("main")["name"]
                    if s.profile == "avatar"
                    else "the active avatar"
                )
            pair = getattr(s, "pair", None) if paired else None
            restoring = bool(_RESTORE.search(words(description)))
            if pair and not source:
                try:
                    anchor = tailoring.binding(pair, s.ensemble, slot)
                    key = "" if restoring else tailoring.style_key(description)
                    found = tailoring.alternatives(s.ensemble, slot).get(key)
                except ValueError:
                    return _notice(
                        "Reopen the saved photo so I can use the right version."
                    )
                if found and (not force or local or restoring):
                    if found != anchor["photo"]:
                        return dict(
                            action="dress",
                            method="photo",
                            photo=found,
                            slot=slot,
                            target=target,
                            anchor=anchor,
                            note=f"I’ll bring back {target}’s {description}.",
                        )
                    person = s.ensemble["slots"][slot]
                    if not person.get("wardrobe") and not person.get("tint"):
                        return _notice(f"{target} is already wearing that.")
                    return dict(
                        action="dress",
                        method="restore",
                        slot=slot,
                        target=target,
                        note=f"I’ll show {target}’s clothes from the photo.",
                    )
                if restoring:
                    return _notice(
                        "I don’t have that combination saved. I’ll leave the other outfit alone."
                    )
                if not local:
                    if not accounts.current().paid or accounts.current().demo:
                        return _notice(
                            "The photo editor is off for this account. You can still use a saved outfit."
                        )
                    if (
                        not description
                        or len(description) > 600
                        or not description.isprintable()
                    ):
                        return _notice(
                            "What would you like them to wear? Give me the main details."
                        )
                    cast = getattr(s, "cast", None)
                    speaker = names[cast["slot"]] if cast else None
                    note = styling.readback(
                        target, description, speaker, photo=True, revised=revised
                    )
                    msg = self.offer(
                        s,
                        "review",
                        kind,
                        description,
                        slot,
                        target,
                        note,
                        False,
                        force,
                        None,
                    )
                    msg.update(photoEdit=True, anchor=anchor)
                    return msg
            if paired and _RESTORE.search(words(description)):
                return {
                    "action": "dress",
                    "slot": slot,
                    "target": target,
                    "method": "restore",
                    "note": "Restoring the original outfit for " + target + ".",
                }
            if not source and re.fullmatch(
                r"(?:(?:plain|simple|solid|basic|regular|classic|cotton|short sleeve|short sleeved|crew neck|unbranded) )*black (?:(?:cotton|crew neck|plain|short sleeve|short sleeved) )*(?:tee|shirt)(?: (?:without (?:a )?(?:logo|graphic)|no (?:logos?|graphics?)))?",
                fabric(words(description)),
            ):
                return {
                    "action": "dress",
                    "slot": slot,
                    "target": target,
                    "method": "tee",
                    "note": "Putting a plain black tee on " + target + " locally.",
                }
            if not source and (not force or local):
                matched = _match(description)
                if len(matched) > 1:
                    return _notice(
                        "Several outfits match. Please use the exact saved name or pick one from the wardrobe."
                    )
                if matched:
                    source = matched[0]["id"]
            if source:
                return {
                    "action": "dress",
                    "slot": slot,
                    "target": target,
                    "method": "saved",
                    "photo": source,
                    "note": "Applying the saved outfit to " + target + ".",
                }
        if local:
            if kind == "appearance":
                return _notice("I’ll keep this local. Choose a saved look or an uploaded photo. No image was ordered.")
            return _notice(
                "I couldn’t find that saved outfit. I’ll keep it local. No image was ordered."
            )
        if not accounts.current().paid:
            return _notice("Paid designs are disabled for this account.")
        if not description or len(description) > 600 or not description.isprintable():
            return _notice(
                "Describe the design briefly without personal details, codes or links."
            )
        flat = kind == "outfit" and (
            paired or s.profile != "avatar" or s.persona != "main"
        )
        if kind == "outfit":
            article = "an" if description[:1].lower() in "aeiou" else "a"
            if description.lower().startswith(("a ", "an ", "the ")) or re.search(
                r"\b(?:pants|trousers|jeans|shorts|leggings|clothes)\b", description
            ):
                article = ""
            note = f"I’ll dress {target} in {article} {description}. ".replace(
                "  ", " "
            )
        elif kind == "appearance" and atelier.framing(description) == "full-body":
            subject = re.sub(
                r"^(?:(?:could|can|would|will) you )?(?:please )?"
                r"(?:(?:create|generate|design|make|draft|give|draw|render|imagine|build) "
                r"(?:me |for me )?|i want |i['’]d like |i would like )",
                "", description.rstrip(".!?"), flags=re.I,
            )
            note = (
                f"I’m picturing {subject}. I’ll show the whole character from head to toe, "
                "including both shoes, and use just the description to create a fictional adult. "
            )
        else:
            note = f"I’ll create a new {kind} based on this request. {description}. "
        note += "That’s one paid OpenAI image. Should I go ahead, or would you like a change?"
        return self.offer(
            s, "review", kind, description, slot, target, note, local, force, None, flat
        )

    def offer(
        self,
        s,
        action,
        kind,
        description,
        slot,
        target,
        note,
        local,
        force,
        source,
        flat=False,
    ):
        msg = {
            "action": action,
            "review": secrets.token_hex(16),
            "kind": kind,
            "description": description,
            "slot": slot,
            "target": target,
            "note": note,
            "flat": flat,
            "local": local,
        }
        self.pending = (
            time.monotonic() + 150,
            self.scope(s),
            msg,
            local,
            force,
            source,
        )
        return msg

    def handle(self, s, text, changes, manual=None):
        s.style_idea = None
        raw = " ".join(text.split())
        normalized = words(raw)
        names = [p["name"] for p in s.ensemble["slots"]] if s.ensemble else []
        incoming = s.proposal if isinstance(s.proposal, dict) else {}
        previous = self.pending
        self.pending = self.ticket = None
        matching = (
            previous
            and previous[0] >= time.monotonic()
            and previous[1] == self.scope(s)
            and incoming.get("review") == previous[2]["review"]
        )
        ack = styling.agree(raw)
        local = bool(_LOCAL.search(normalized))
        clear_no = styling.decline(raw)
        if (manual or incoming.get("review") or _CLOTH.search(normalized)) and (
            atelier.SENSITIVE.search(raw) or "@" in raw
        ):
            return _notice("Please leave out personal details, links and codes.")
        if manual:
            if not changes:
                return _notice("Appearance changes are turned off.")
            if manual == "outfit":
                if names and getattr(s, "pair", None):
                    parsed = styling.request(raw, names)
                    if parsed:
                        return self.propose(
                            s, manual, parsed[1], parsed[0], force=True, local=local
                        )
                return self.propose(
                    s,
                    manual,
                    spec(raw, names) if names else raw,
                    wearer(normalized, names),
                    force=True,
                    local=local,
                )
            return self.propose(s, manual, raw, local=local)
        if incoming.get("review") and not matching:
            return {
                "action": "dismiss",
                "note": "That proposal changed or expired. Please ask again. No image was ordered.",
            }
        if matching:
            _, _, draft, held_local, force, source = previous
            if clear_no or not changes:
                return {"action": "dismiss", "note": "Sure, I’ll leave it as it is."}
            if ack:
                if not accounts.current().paid or accounts.current().demo:
                    return _notice("Paid designs are disabled for this account.")
                if draft["action"] != "review" or incoming.get("heard") is not True:
                    self.pending = previous
                    return dict(draft, replay=True)
                data = {
                    "kind": draft["kind"],
                    "description": draft["description"],
                    "confirm": True,
                    "intent": secrets.token_hex(16),
                }
                if draft.get("photoEdit"):
                    data.update(garment="photo", anchor=copy.deepcopy(draft["anchor"]))
                elif draft["flat"]:
                    data["garment"] = "flat"
                self.last = (draft["kind"], draft["description"], draft["target"])
                self.ticket = (time.monotonic() + 25, accounts.current(), data)
                return {
                    "action": "order",
                    "review": draft["review"],
                    "order": data,
                    "note": "I’ll get that started.",
                }
            which = draft["action"] == "which"
            typ = draft["kind"]
            if typ == "outfit" and getattr(s, "pair", None):
                slot = styling.wearer(raw, names, draft["slot"])
                updated = styling.revise(draft["description"], raw, names)
                if which and slot is None:
                    self.pending = previous
                    return draft
                if not updated:
                    if local or held_local:
                        return _notice(
                            "I’ll keep it local. Which saved outfit would you like?"
                        )
                    # A question or request for suggestions goes to the speaking
                    # avatar. It cannot spend the now-invalidated proposal.
                    if re.search(
                        r"\b(?:suggest|ideas?|recommend|how about|what about|what would|what else|what do you think)\b",
                        normalized,
                    ):
                        s.style_idea = dict(
                            wearer=draft["target"],
                            design=draft["description"],
                            slot=draft["slot"],
                        )
                        return None
                    return {
                        "action": "dismiss",
                        "note": "Let’s pause there. What would you like instead?",
                    }
                return self.propose(
                    s,
                    typ,
                    updated,
                    slot,
                    local=local or held_local,
                    force=force and which,
                    revised=not which,
                    source=source
                    if which and updated == draft["description"]
                    else None,
                )
            slot = wearer(normalized, names, draft["slot"]) if typ == "outfit" else None
            desc = spec(raw, names) if typ == "outfit" else raw.rstrip(".!?")
            if which and slot is None:
                self.pending = previous
                return draft
            if re.match(
                r"^(?:yes |yeah )?(?:don t|do not|no more|stop|cancel|never mind|forget|not now|never)\b",
                normalized,
            ):
                return {"action": "dismiss", "note": "Sure, I’ll leave it as it is."}
            if (
                which
                or _EDIT.match(normalized)
                or local
                or _COLOR.search(normalized)
                or _CLOTH.search(normalized)
                or (typ == "appearance" and atelier.framing(raw))
                or normalized.endswith(" instead")
                or slot != draft["slot"]
            ):
                if typ == "outfit" and desc.startswith("not "):
                    return {
                        "action": "dismiss",
                        "note": "I stopped the order. Please describe the replacement.",
                    }
                if typ != "outfit":
                    desc = re.sub(
                        r"^(?:no[, ]+|actually[, ]+)?(?:make it |change it to |use )",
                        "",
                        desc,
                        flags=re.IGNORECASE,
                    )
                details = _updated(draft["description"], desc)
                if typ == "appearance" and desc and _CLOTH.search(desc):
                    # A clothing correction must not silently lose framing.
                    details = draft["description"] + ", " + desc
                return self.propose(
                    s,
                    typ,
                    details,
                    slot,
                    local=local or held_local,
                    force=force and which,
                    source=source if which and not desc else None,
                )
            return {
                "action": "dismiss",
                "note": "I put that order aside. No image was ordered.",
            }
        if (ack or clear_no) and previous:
            return _notice("There is no matching current order. Nothing was purchased.")
        normalized = fabric(normalized)
        intent = re.search(
            r"\b(?:please|give|want|wear|needs|change|switch|create|generate|design|draft|make|try|dress|put|get|have|like|order|restore|return|remove|use|show|for|into|can|could|add|on)\b",
            normalized,
        )
        clothing = _CLOTH.search(normalized) or _RESTORE.search(normalized)
        explicit = (
            clothing
            and (intent or len(normalized.split()) < 7)
            and not re.search(
                r"\b(?:do not|don t|didn t|wasn t|never|not|won t|cancel|who|why|what|where|whether|how much|yesterday|asked|thought|said)\b",
                normalized,
            )
        )
        if re.search(r"\bseed\b", normalized) and not local:
            seed = commands.control(raw, s.proposal, changes)
            if seed and seed["action"] == "info":
                return seed
        if _figure_request(raw):
            if not changes:
                return _notice("Appearance changes are turned off.")
            return self.propose(s, "appearance", raw, local=local)
        if names and getattr(s, "pair", None):
            request = styling.request(raw, names)
            if request:
                if not changes:
                    return _notice("Outfit changes are turned off.")
                slot, details = request
                return self.propose(
                    s,
                    "outfit",
                    details,
                    slot,
                    local=local,
                    force=bool(_NEW.search(normalized)) and not local,
                )
            if not clothing and re.match(
                r"^(?:(?:actually|please) )?(?:change|make|add|drop|remove|switch|replace|turn) (?:the |a |an )?(?:collar|lapels?|buttons?|rhinestones?|studs?|sleeves?|cuffs?|trim|hem|zipper|pockets?)\b",
                normalized,
            ):
                # A visible saved photo is durable context for a follow-up.
                # Do not infer a wearer from a stale proposal or another scene.
                _, styles = tailoring.versions(s.ensemble)
                slot = styling.wearer(raw, names)
                candidates = [
                    i
                    for i, v in enumerate(styles)
                    if v
                    and not s.ensemble["slots"][i].get("wardrobe")
                    and (slot is None or i == slot)
                ]
                if len(candidates) == 1 and changes:
                    index = candidates[0]
                    update = styling.revise(styles[index], raw, names)
                    if update:
                        return self.propose(s, "outfit", update, index, local=local)
                return _notice(
                    "Which outfit should I change? Tell me who’s wearing it and what to adjust."
                )
            if clothing and not (explicit and _RESTORE.search(normalized)):
                if local:
                    return _notice(
                        "I’ll keep it local. Which saved outfit and who should wear it?"
                    )
                return None
        if names and explicit:
            if not changes:
                return _notice("Outfit changes are turned off.")
            slot = wearer(normalized, names)
            desc = spec(raw, names)
            if _RESTORE.search(normalized):
                desc = "original outfit"
            return self.propose(
                s,
                "outfit",
                desc,
                slot,
                local=local,
                force=bool(_NEW.search(normalized)) and not local,
            )
        if (
            not names
            and changes
            and explicit
            and re.fullmatch(r"(?:plain )?black (?:tee|shirt)", spec(raw, []))
        ):
            return self.propose(s, "outfit", spec(raw, []))
        command = commands.control(raw, s.proposal, changes)
        if command and command["action"] == "draft":
            if command["kind"] == "outfit":
                return self.propose(
                    s,
                    "outfit",
                    spec(raw, names),
                    wearer(normalized, names),
                    local=local,
                )
            return self.propose(s, command["kind"], command["description"], local=local)
        if command and command["action"] == "variation" and self.last:
            typ, details, target = self.last
            slot = names.index(target) if target and target in names else None
            return self.propose(s, typ, details, slot, force=True)
        if names and command and command["action"] == "local_draft":
            return self.propose(
                s, "outfit", spec(raw, names), wearer(normalized, names), local=True
            )
        return command
