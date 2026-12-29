"""How full a desk box's battery is, and answering when someone asks.

A box can only measure its battery's voltage. Nothing on it tells whether it's plugged in, and while it is,
the voltage (so the level) reads high.
"""

import re

#: Millivolts and percent for a lithium battery with a box running on it. The box switches off near the bottom.
_CURVE = [(3400, 0), (3610, 5), (3690, 10), (3730, 20), (3770, 30), (3800, 40), (3840, 50), (3870, 60), (3950, 70), (4020, 80), (4100, 90), (4160, 100)]
_LOW = 20

_ABOUT = {"battery", "batteries", "charged", "charging"}
_ASKING = set("what whats how hows is are do check show tell level levels percent percentage life status left low".split())
#: A question made only of these words is about boB. "The bedroom sensor's battery" has others, and goes to the house.
_KNOWN = _ABOUT | _ASKING | set(
    "hey hi ok okay please bob bobs can could will you your yours youre yourself me the this its it s re a of on in at for and have has got get "
    "need much many full fully empty dead dying good fine enough any charge power juice remaining still now right currently current today doing looking "
    "running out long last box boxes boxs desk buddy device devices screen all to be give read".split())


def percent(millivolts: int) -> int | None:
    """To the nearest 5, as voltage is only a rough guide. None: there's no battery."""
    if millivolts < 2500:
        return None
    for (low, less), (high, more) in zip(_CURVE, _CURVE[1:]):
        if millivolts <= high:
            return max(0, round((less + (more - less) * (millivolts - low) / (high - low)) / 5) * 5)
    return 100


def _said(text: str) -> set[str]:
    return set(re.findall(r"[a-z0-9]+", re.sub(r"['’]", "", text.lower())))


def _names(name: str, said: set[str]) -> bool:
    """Whether this box was meant by name, perhaps as "cyd-1's"."""
    own = _said(name)
    return bool(own - _KNOWN) and all(w in said or w + "s" in said for w in own)


def asked(text: str, names: list[str]) -> bool:
    """Is this about the battery of boB, or of one of these boxes?"""
    said = _said(text)
    known = _KNOWN.union(*({w, w + "s"} for n in names if _names(n, said) for w in _said(n)))
    return bool(said & _ABOUT and said & _ASKING) and said <= known


def answer(text: str, boxes: list[dict]) -> tuple[str, str, str]:
    """Reply, thought and face. Each box: name, percent, on (connected now), here (the one being talked to)."""
    if not boxes:
        return "None of your desk boxes has told me its battery level yet. They do from version 0.6 on.", "No idea, honestly.", "content"
    said = _said(text)
    chosen = [b for b in boxes if _names(b["name"], said)] or ("batteries" not in said and [b for b in boxes if b["here"]]) or boxes
    lines = []
    for b in chosen:
        level, name = b["percent"], b["name"]
        if level is None:
            lines.append("I don't have a battery in this box." if b["here"] else f"{name} has no battery.")
        elif not b["on"]:
            lines.append(f"{name} is off or out of reach. It was at about {level}% when I last heard from it.")
        else:
            lines.append(f"{'My battery' if b['here'] else name} is at about {level}%." + (" It needs plugging in soon." if level <= _LOW else ""))
    if "charging" in said:
        lines.append("I can't tell whether it's plugged in.")
    levels = [b["percent"] for b in chosen if b["percent"] is not None]
    thought = f"Battery: {levels[0]}%" if len(levels) == 1 else "Counting electrons."
    return " ".join(lines), thought, "sleepy" if levels and min(levels) <= _LOW else "happy"
