"""Is this message a clear yes, and nothing else?

This decides whether money is spent, so an AI doesn't decide it. Every word must
be one we expect in a yes. "Yes but make it two" has other words, so it isn't one.
"""

# One of these is enough on its own.
YES_WORDS = set(
    "yes y yeah yep yup yess sure ok okay k confirm confirmed proceed "
    "haan han ha haa theek thik avunu sare "
    "हाँ हां ठीक అవును సరే 👍 ✅".split()
)
# These may come with a yes, but mean nothing alone.
EXTRA_WORDS = set(
    "please pls go ahead place the order it do that this is now looks sounds good fine great perfect "
    "ji kar karo do hai cheyyi cheyi pettu thanks thank you genie है".split()
)
# A yes without a yes word.
YES_PHRASES = {
    "go ahead", "place it", "place order", "place the order", "order it", "do it", "looks good", "sounds good",
    "kar do", "order kar do", "order karo", "order cheyyi", "order pettu",
}  # fmt: skip


def is_clear_yes(message: str) -> bool:
    if "?" in message:
        return False
    text = message.lower()
    # A fixed list on purpose. "Remove everything that isn't a letter" would
    # also remove the vowel signs in Hindi and Telugu.
    for mark in ".,!;:-\"'":
        text = text.replace(mark, " ")
    words = text.split()
    if " ".join(words) in YES_PHRASES:
        return True
    return any(word in YES_WORDS for word in words) and all(word in YES_WORDS | EXTRA_WORDS for word in words)
