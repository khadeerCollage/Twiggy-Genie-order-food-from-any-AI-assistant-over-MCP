"""Is this message a clear yes, and nothing else?

This decides whether money is spent, so an AI doesn't decide it. Every word must
be one we expect in a yes. "Yes but make it two" has other words, so it isn't one.
When in doubt the answer is no: then Genie simply shows the order again.
"""

import unicodedata

# One of these is enough on its own.
YES_WORDS = set(
    "yes y yeah yep yup yess sure ok okay k confirm confirmed proceed "
    "haan han haanji theek thik avunu sare "
    "हाँ हां ठीक అవును సరే 👍 ✅".split()
)
# These may come with a yes, but mean nothing alone. "do" is missing on purpose:
# in Hinglish it means two, so "haan do kar do" is "yes, make it two". "Is" is
# missing because "is this ok" is a question, even without a question mark.
EXTRA_WORDS = set(
    "please pls go ahead place the order it that this now looks sounds good fine great perfect my i for me lets right "
    "ji kar karo hai cheyyi cheyi pettu genie है DO_IT".split()
)
# A yes without a yes word.
YES_PHRASES = {
    "go ahead", "place it", "place order", "place the order", "place my order", "order it", "DO_IT", "looks good",
    "sounds good", "order DO_IT", "order karo", "order cheyyi", "order pettu",
}  # fmt: skip


def is_clear_yes(message: str) -> bool:
    if "?" in message:
        return False
    text = message.lower()
    # A fixed list on purpose. "Remove everything that isn't a letter" would
    # also remove the vowel signs in Hindi and Telugu.
    for mark in ".,!;:-…\"'’":
        text = text.replace(mark, " " if mark not in "'’" else "")
    # Other emoji say nothing: "yes please 🙏".
    text = "".join(c for c in text if c in "👍✅" or unicodedata.category(c) not in ("So", "Sk") and c != "\ufe0f")
    text = " ".join(text.split())
    # The two uses of "do" that don't mean two.
    text = f" {text} ".replace(" do it ", " DO_IT ").replace(" kar do ", " DO_IT ").replace(" kardo ", " DO_IT ").strip()
    words = text.split()
    if text in YES_PHRASES:
        return True
    # "please go ahead" and "looks good, place it" are a yes too, if no other word comes with them.
    says_yes = any(word in YES_WORDS for word in words) or any(f" {phrase} " in f" {text} " for phrase in YES_PHRASES)
    return says_yes and all(word in YES_WORDS | EXTRA_WORDS for word in words)
