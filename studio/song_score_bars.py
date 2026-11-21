"""Apply score-derived bar counts to an existing research draft."""
from urllib.parse import urlsplit

from .song_map import INTEGER, OPTIONAL_TEXT, TEXT, array, obj, validate_shape


SCORE_SCHEMA = obj(
    sections=array(obj(name=TEXT, bar_count=INTEGER, source_url=OPTIONAL_TEXT, location=OPTIONAL_TEXT)),
    limitation=TEXT,
)


def apply_score_bars(song, answer, search_urls):
    """Keep the draft intact if the chart contradicts its section layout or coordinates."""
    validate_shape(answer, SCORE_SCHEMA)
    proposed = answer["sections"]
    sections = song["arrangement"]["sections"]
    source = song["source_map"]
    source_sections = source["sections"]
    names = [section["name"] for section in sections]
    if not proposed:
        return []
    if names != [section["name"] for section in proposed] or names != [section["name"] for section in source_sections]:
        raise ValueError("The score did not confirm the draft section order.")

    changes = []
    next_bar = 1
    for section, raw, choice in zip(sections, source_sections, proposed):
        count = choice["bar_count"]
        if count is not None:
            url = choice["source_url"]
            location = choice["location"]
            parsed = urlsplit(url or "")
            if (not 1 <= count <= 10000 or url not in search_urls or parsed.scheme != "https"
                    or not parsed.hostname or parsed.username or parsed.password
                    or not location or not location.strip()):
                raise ValueError("The score result lacked a supported measure count, source URL or measure locator.")
        existing = section.get("bars")
        known = [value for value in (existing, section.get("bar_count"), raw.get("bar_count")) if value is not None]
        if any(value != known[0] for value in known) or (known and count is not None and count != known[0]):
            raise ValueError("The score conflicts with existing bar counts.")
        length = known[0] if known else count
        last_bar = next_bar + length - 1 if next_bar is not None and length is not None else None
        for name, expected in (("start_bar", next_bar), ("end_bar", last_bar)):
            if expected is not None and any(value not in (None, expected) for value in (section.get(name), raw.get(name))):
                raise ValueError("The score conflicts with existing bar ranges.")
        if existing is None and count is not None:
            if any(type(chord.get("bar")) is int and chord["bar"] > count for chord in section.get("chords", [])):
                raise ValueError("The score conflicts with an existing chord position.")
            changes.append((section, raw, choice, next_bar, last_bar))
        next_bar = last_bar + 1 if last_bar is not None else None

    recovered = []
    for section, raw, choice, start, end in changes:
        count, url, location = (choice[key] for key in ("bar_count", "source_url", "location"))
        for item in (section, raw):
            item["bar_count"] = count
            if start is not None:
                item.update(start_bar=start, end_bar=end)
        section.update(bars=count, bar_count_basis="published score, pending recording review")
        evidence = {"name": section["name"], "bar_count": count, "source_url": url, "location": location}
        recovered.append(evidence)
        citation = {"description": f"Score measures for {section['name']} ({location}).", "url": url}
        for citations in (song.setdefault("sources", []), source.setdefault("sources", [])):
            if citation not in citations:
                citations.append(citation)
    return recovered
