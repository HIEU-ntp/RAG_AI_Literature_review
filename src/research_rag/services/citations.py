def to_bibtex(title: str, authors: str, year: str, url: str, key: str) -> str:
    safe_key = key.replace(" ", "_")
    return (
        f"@article{{{safe_key},\n"
        f"  title={{ {title} }},\n"
        f"  author={{ {authors} }},\n"
        f"  year={{ {year} }},\n"
        f"  url={{ {url} }}\n"
        "}\n"
    )


def to_apa(title: str, authors: str, year: str, venue: str, url: str) -> str:
    year_text = year or "n.d."
    venue_text = f" {venue}." if venue else ""
    url_text = f" {url}" if url else ""
    return f"{authors} ({year_text}). {title}.{venue_text}{url_text}".strip()
