"""How amounts are written: ₹2,352 and ₹1,23,456, the Indian way, like the website."""


def rupees(amount: int) -> str:
    digits = str(abs(amount))
    head, last_three = digits[:-3], digits[-3:]
    groups = []
    while head:  # after the last three digits, India groups by two
        groups.insert(0, head[-2:])
        head = head[:-2]
    return ("-" if amount < 0 else "") + "₹" + ",".join([*groups, last_three])
