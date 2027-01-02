"""Find topics in a bill that its main topic would not lead you to expect.

The Library of Congress gives a bill one main topic, such as Taxation, and
sometimes detailed subjects, such as Abortion. We look at which main topic each
subject usually comes with. A subject that mostly belongs to another topic, and
is unusual for this bill's own, is listed under that other topic.
"""
from collections import Counter, defaultdict

MAX_LEARN = 60      # bills with more subjects cover everything, so they teach nothing
MIN_USES = 5        # rarer subjects have no usual topic
USUAL = 0.35        # least share of uses for a topic to count as a subject's usual one
UNEXPECTED = 0.15   # most a subject may be used with the bill's own topic
MAIN_SUBJECTS = 5
PLACES = set("""Alabama Alaska Arizona Arkansas California Colorado Connecticut Delaware Florida Georgia Hawaii Idaho
Illinois Indiana Iowa Kansas Kentucky Louisiana Maine Maryland Massachusetts Michigan Minnesota Mississippi Missouri
Montana Nebraska Nevada Ohio Oklahoma Oregon Pennsylvania Tennessee Texas Utah Vermont Virginia Wisconsin Wyoming""".split()) | {
    "New Hampshire", "New Jersey", "New Mexico", "New York State", "New York City", "North Carolina", "North Dakota",
    "Rhode Island", "South Carolina", "South Dakota", "Washington State", "West Virginia", "District of Columbia",
    "Puerto Rico", "Guam", "American Samoa", "Virgin Islands", "Northern Mariana Islands"}


def add_topics(bills: list[dict]) -> None:
    """Replace each bill's subjects with "subjects" (on its main topic) and "also" (other topics)."""
    uses: dict[str, Counter] = defaultdict(Counter)
    for bill in bills:
        if bill["topic"] and len(bill["subjects"]) <= MAX_LEARN:
            for subject in bill["subjects"]:
                uses[subject][bill["topic"]] += 1
    for bill in bills:
        main, also = [], defaultdict(list)
        for subject in bill.pop("subjects"):
            counts = uses.get(subject)
            if not counts or not bill["topic"] or subject in PLACES:
                continue
            total = counts.total()
            usual, most = counts.most_common(1)[0]
            if usual == bill["topic"]:
                if total >= MIN_USES:
                    main.append((most / total, subject))
            elif total >= MIN_USES and most / total >= USUAL and counts[bill["topic"]] / total <= UNEXPECTED:
                also[usual].append(subject)
        if main:
            bill["subjects"] = [s for _, s in sorted(main, key=lambda m: (-m[0], m[1]))[:MAIN_SUBJECTS]]
        if also:
            bill["also"] = dict(sorted(also.items(), key=lambda a: (-len(a[1]), a[0])))
