"""Local studio commands. Only fresh user input can answer a displayed proposal."""

import re

SMALL = "zero one two three four five six seven eight nine".split()
TENS = "zero ten twenty thirty forty fifty sixty seventy eighty ninety".split()
CODE = {str(n): n for n in range(20, 100)}
CODE.update(
    {TENS[n // 10] + (" " + SMALL[n % 10] if n % 10 else ""): n for n in range(20, 100)}
)
CODE.update({SMALL[n // 10] + " " + SMALL[n % 10]: n for n in range(20, 100)})
LEAD = r"(?:(?:hey |hi )?avatar )?(?:(?:could|can|would|will) you )?(?:please )?"
DESIGN = re.compile(
    LEAD
    + r"(?:create|generate|design|make|draft|give|draw|render|try|imagine|build|tailor|sew|change into|put on) (?:me |yourself |us |for me )?(.+)"
)
TERMS = {
    "appearance": r"appearance|avatar|face|portrait|hairstyle|haircut|look with|hair|eyes|freckles",
    "scene": r"scene|view outside|landscape|background|backdrop|scenery|vista|seascape|outdoor view|window view",
    "outfit": r"outfit|wardrobe|clothing|clothes|costume|gown|tuxedo|dress|suit|cloak|jacket|sweater|jumper|blouse|hoodie|top|blazer|uniform|tunic|vest|sweatshirt|coat|shirt|poncho|cardigan|jumpsuit|parka|robe|bodice|waistcoat|sari|kimono|cape|overalls|turtleneck",
}


def control(text, pending=None, changes=True):
    if not text:
        return
    words = re.sub(r"[^a-z0-9]+", " ", text.lower()).strip()
    command = re.sub("^" + LEAD, "", words, count=1).removesuffix(" please")
    kind = pending.get("kind") if isinstance(pending, dict) else None

    def result(action, note="", **kwargs):
        return {"action": action, "note": note, **kwargs}

    if (
        re.fullmatch(
            r"(?:cancel|discard|dismiss|never mind|nevermind)(?: (?:the |this )?(?:draft|design|preview|image))?",
            command,
        )
        and kind
    ):
        return result("discard", "Proposal dismissed.")
    if re.fullmatch(
        r"(?:cancel|stop) (?:the |this )?(?:(?:worker|host|modal) )?(?:fitting|fit|preparation|expression processing)",
        command,
    ):
        return result("stopFit", "Checking the active fitting job.")
    local_request = re.search(
        r"\b(?:(?:keep|do|make|render|run|stay|use)(?: this| that| everything| the job| it| things)? (?:strictly )?(?:local|locally)|local only|no cloud|don t use (?:the )?cloud)\b",
        command,
    )
    if local_request or kind == "local" or command == "approve local outfit":
        if not changes:
            return result(
                "info", "Self-modification is off. This request stayed local."
            )
        if (
            kind == "local"
            and "approve" in command
            and command != "approve local outfit"
        ):
            return result(
                "info",
                "Only the local outfit is pending. No other approval was accepted.",
            )
        if command == "approve local outfit":
            if kind == "local":
                return result("local_apply", "Applying your confirmed local outfit.")
            return result("info", "Review a local outfit first.")
        return result(
            "local_draft",
            "Checking saved outfits on this computer.",
            description=text.strip()[:1200],
        )
    if not changes:
        if command.startswith(
            ("approve paid", "approve worker", "i have permission approve")
        ):
            return result(
                "info",
                "Self-modification is off in Settings. Use the manual controls or turn it on.",
            )
        return
    if (
        re.search(r"\bseed\b", command)
        and re.search(
            r"\b(?:image|change|different|new|set|random|use|number|[0-9]+)\b", command
        )
        and "photo" not in command
    ):
        return result(
            "info",
            "OpenAI images have no numeric seed control. Say “another variation” for a fresh draft, or reuse the saved image exactly.",
        )
    destination = re.fullmatch(
        r"(?:choose|select|switch to|use) (worker|host|modal) for (?:fitting|expression rendering|the next fit)",
        command,
    )
    if destination:
        return result(
            "compute",
            "Checking expression rendering availability.",
            backend=destination[1].replace(" ", ""),
        )
    fitting = re.fullmatch(
        r"(i have permission )?approve (worker|host|paid modal) fitting(?: (.+))?",
        command,
    )
    if fitting:
        backend = fitting[2].removeprefix("paid ").replace(" ", "")
        if (
            kind == "fit"
            and pending.get("backend", "worker") == backend
            and (fitting[1] or pending.get("generated") is True)
        ):
            if backend == "modal":
                if fitting[3] and CODE.get(fitting[3], -1) == pending.get("code"):
                    return result("fit", "Approved one paid GPU fit.")
            elif not fitting[3]:
                return result("fit", "Fitting approved for this portrait.")
        return result(
            "info",
            "No job started. Use the exact phrase on the portrait, including permission for an upload.",
        )
    if command.startswith(
        ("approve paid", "approve the paid", "i have permission approve paid")
    ):
        number = re.fullmatch(r"approve (?:the )?paid image (.+)", command)
        if (
            kind == "design"
            and number
            and CODE.get(number[1], -1) == pending.get("code")
        ):
            return result("generate", "Approved one paid image.")
        return result(
            "info",
            "No charge. Use the approval phrase and number on the current proposal.",
        )
    if command in {
        "use this photo",
        "use this photo as your face",
        "use my photo as your face",
        "use this portrait",
        "use this photo as a seed",
        "preview this portrait",
        "try this photo as your avatar",
        "use my upload as your avatar",
    }:
        return result("preview", "Checking the selected portrait.")
    if command in {
        "another variation",
        "try a different variation",
        "try another variation",
        "make a new variation",
        "new variation",
        "try a fresh variation",
        "make another version",
        "generate another version",
    }:
        return result("variation", "Each variation needs its own approval.")
    if command in {
        "switch back to avatar",
        "restore your original face",
        "use your original face",
        "switch back to your original face",
        "restore avatar",
        "original appearance",
    }:
        return result("original", "Restoring Avatar’s original face.")
    if command in {
        "wear the new look",
        "use the new look",
        "switch to the new look",
        "use the new face",
        "switch to the new face",
        "use the latest look",
        "switch to the latest look",
    }:
        return result("latest", "Checking for a prepared look.")
    # Only intercept clear creation requests. Other messages use the selected
    # conversation/director models, including library search and nuanced edits.
    match = DESIGN.fullmatch(words)
    if match and len(text) <= 1200:
        details = match[1]
        explicit = re.search(
            r"\b(?:new|brand new|fresh|different|custom|original|totally new)\b",
            details,
        )
        if not explicit and not re.match(
            LEAD + r"(?:create|generate|design|draft|draw|render|tailor|sew) ", words
        ):
            return
        for typ, pattern in TERMS.items():
            if re.search(r"\b(?:" + pattern + r")\b", details) or (
                typ == "appearance"
                and re.search(r"\b(?:new|different) look\b", details)
            ):
                return result(
                    "draft",
                    "Draft only. Review the description and approve one paid image if you like it.",
                    kind=typ,
                    description=text.strip(),
                )
