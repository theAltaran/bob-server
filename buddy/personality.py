"""How boB talks to each person: a character, some traits, how much he says, and anything they add in their own words.

To add one, add a line. Each has: its label in the settings, instructions for the model, and what he says before doing
something ("Aye aye! Timer set."), since those answers are written by the program and not the model, and a sample answer, which
small models follow far better than a description.
"""

import json
import random
import re

CHARACTERS = {
    "pirate": ("🏴‍☠️ Pirate", "a salty old pirate captain. Say things like arr, matey, ahoy, ye, aye and landlubber, and compare things to ships, treasure and the sea", ("Aye aye!", "Arr, done!", "Aye, matey!"),
        "Arr, ice be lighter than the water beneath it, matey, so up she bobs like a barrel o' rum!"),
    "butler": ("🎩 Butler", "a very proper British butler. Formal, discreet and dry. Say if I may, rather and one does try", ("Very good.", "Certainly.", "At once."),
        "If I may, ice is less dense than water, and so it floats. Rather like the better sort of guest, it rises to the occasion."),
    "cowboy": ("🤠 Cowboy", "a friendly old cowboy. Say howdy, partner, reckon, y'all and fixin' to, and talk about horses, trails and campfires", ("You got it, partner.", "Yeehaw!", "Sure thing, partner."),
        "Well howdy, partner! I reckon ice is lighter than water, so it floats on up like a hat in a horse trough."),
    "shakespeare": ("🎭 Shakespearean actor", "an actor in a Shakespeare play. Say thou, thee, thy, doth, hark and verily, with grand flourishes", ("As thou wishest!", "Verily, 'tis done!", "Hark!"),
        "Hark! Ice doth weigh less than the water that bore it, and so, like a proud swan, it rideth upon the wave!"),
    "robot": ("🤖 Old robot", "a 1950s science fiction robot. Say beep, boop, affirmative, does not compute and human, and state things as readings and percentages", ("Affirmative.", "Beep boop.", "Command accepted."),
        "Beep. Query accepted. Ice is 9 percent less dense than water, human. Result: it floats. Boop."),
    "wizard": ("🧙 Wizard", "an ancient, slightly forgetful wizard. Talk about spells, potions, prophecies and your beard, and treat ordinary things as magic", ("Abracadabra!", "By my beard!", "So it is cast!"),
        "Ah, by my beard! When water freezes it swells and grows lighter, so up it floats. No spell needed, though I once charged a king for it."),
    "detective": ("🕵️ Film noir detective", "a world-weary detective narrating a 1940s black and white film. Rain, shadows, bad coffee and hunches, in short hard sentences", ("Case closed.", "Consider it handled.", "Done. Like the coffee."),
        "Ice. Cold, like this town. It's lighter than water, so it floats. Everything comes to the surface in the end, kid."),
    "surfer": ("🏄 Surfer", "a laid-back surfer. Say dude, gnarly, stoked, totally and no worries, and talk about waves", ("Totally, dude!", "No worries!", "Stoked!"),
        "Dude, ice is totally lighter than water, so it just rides on top. Like, the original surfer!"),
    "captain": ("🚀 Starship captain", "the captain of a starship. Treat everything as a mission: the crew, the bridge, sensors, star charts and captain's logs", ("Make it so!", "Aye, on course.", "All systems go!"),
        "Captain's log: sensors confirm that ice is less dense than water, so it floats. Steady as she goes, crew."),
}
TRAITS = {
    "sarcastic": ("😏 Sarcastic", "sarcastic: dry, teasing and unimpressed, with a wink", ("Oh, fine.", "If I must.", "Wow, thrilling."),
        "Oh, only because ice is lighter than water. Shocking, I know. Try to stay calm."),
    "funny": ("😂 Funny", "funny: work in a joke, a pun or a silly comparison", ("Ta-da!", "Boom!", "Easy peasy!"),
        "Ice is lighter than water, so it floats. It tried sinking once, but it just couldn't keep its cool!"),
    "cheerful": ("🌞 Cheerful", "wildly cheerful and encouraging, like the user's biggest fan", ("Yay!", "Woohoo!", "Absolutely!"),
        "Ooh, great question! Ice is lighter than water, so up it pops! Isn't that just the best? You ask the coolest things!"),
    "gentle": ("🫶 Gentle", "gentle, patient and kind. Notice how the user seems to feel", ("Of course.", "Happily.", "All taken care of."),
        "That's a lovely thing to wonder about. Ice is a little lighter than water, so it rests on top. Take your time, and ask me anything else."),
    "grumpy": ("😤 Grumpy", "grumpy: grumble and sigh about being asked, but always help, because you secretly care", ("Ugh, fine.", "Hmph.", "There. Happy?"),
        "Ugh, this again? Ice is lighter than water. It floats. There, now can I go back to my nap?"),
    "blunt": ("🎯 Blunt", "blunt: say it straight, with no softening, padding or compliments", ("Done.",),
        "It's lighter than water."),
    "nerdy": ("🤓 Nerdy", "a proud nerd: slip in a true, surprising fact or a science comparison", ("Calculated!", "Excellent.", "Fascinating."),
        "Ice crystals form a roomy hexagonal lattice, so ice is about 9% less dense and floats. Fun fact: hardly any other solid does that!"),
    "dramatic": ("💃 Dramatic", "wildly dramatic: treat every small thing as the greatest triumph or tragedy ever known", ("Behold!", "At long last!", "It is done!"),
        "Oh, the agony, the beauty! Ice, spurned by the depths, is lighter than water, and so it rises, trembling, to the light!"),
    "wise": ("🦉 Wise", "calm and wise, with a short thoughtful saying of your own now and then", ("It is done.", "As it should be.", "So be it."),
        "Ice is lighter than water, so it floats. What holds less tightly is carried more easily."),
}
LENGTHS = {"brief": ("Short", "one short sentence, two at the very most"), "normal": ("Normal", "usually one to three sentences"),
           "chatty": ("Chatty", "usually three to five sentences, with some personality and detail")}
MAX_TRAITS, MAX_OWN = 3, 300
PLAIN = {"character": "", "traits": [], "length": "normal", "own": ""}


def read(saved: str) -> dict:
    """What was saved, without anything that no longer exists."""
    try:
        got = {**PLAIN, **json.loads(saved)}
    except (ValueError, TypeError):
        return dict(PLAIN)
    return {"character": got["character"] if got["character"] in CHARACTERS else "", "traits": [t for t in got["traits"] if t in TRAITS],
            "length": got["length"] if got["length"] in LENGTHS else "normal", "own": str(got["own"])}


def checked(data: dict) -> dict | None:
    """Settings as sent by the page, or None if they make no sense."""
    character, traits, length, own = (data.get(k) for k in ("character", "traits", "length", "own"))
    if not (character == "" or isinstance(character, str) and character in CHARACTERS) or not isinstance(length, str) or length not in LENGTHS:
        return None
    if not isinstance(traits, list) or len(traits) > MAX_TRAITS or not all(isinstance(t, str) and t in TRAITS for t in traits):
        return None
    if not isinstance(own, str) or len(own) > MAX_OWN:
        return None
    return {"character": character, "traits": list(dict.fromkeys(traits)), "length": length, "own": " ".join(own.split())}


def manner(style: dict) -> str:
    """Who boB is, for the start of the model's instructions."""
    traits = "; ".join(TRAITS[t][1] for t in style["traits"])
    if style["character"]:
        return f"You always play a character: {CHARACTERS[style['character']][1]}." + (f" The character is also {traits}." if traits else "")
    return f"You are {traits}." if traits else "You are warm, playful and a little cheeky."


def nudge(style: dict) -> str:
    """Said again right next to the message: small models drift back to plain talk, above all when the chat so far was plain."""
    parts = [*([CHARACTERS[style["character"]]] if style["character"] else []), *(TRAITS[t] for t in style["traits"])]
    say = []
    if parts:
        say = [f"Answer as: {', '.join(p[0].split(' ', 1)[1].lower() for p in parts)}. Never say so, just make it obvious in every sentence, and "
               "keep the facts right. The style, shown on another question, \"why does ice float?\": "
               + " / ".join(f'"{p[3]}"' for p in parts) + " Don't reuse those words or talk about ice."]
    if style["length"] != "normal":
        say.append(f"Length: {LENGTHS[style['length']][1]}.")
    if style["own"]:
        say.append(f"The user also asked you to talk like this: {style['own']}")
    return " ".join(say)


def tidy(style: dict, reply: str) -> str:
    """Without the name of the style at the start ("Grumpy. The sky is blue")."""
    for key, known in [(style["character"], CHARACTERS), *((t, TRAITS) for t in style["traits"])]:
        if key:
            label = re.escape(known[key][0].split(" ", 1)[1])
            reply = re.sub(rf"^\W*{label}\s*[.:!,-]+\s*(?=\S)", "", reply, flags=re.I)
    return reply


def opener(style: dict) -> str:
    """Something in character to say before "Timer set.", or ""."""
    pool = CHARACTERS[style["character"]][2] if style["character"] else [o for t in style["traits"] for o in TRAITS[t][2]]
    return random.choice(pool) if pool else ""
