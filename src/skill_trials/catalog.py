"""Search the public skill metadata shipped with this release."""

import json
import unicodedata

from .checks import Invalid
from .export import asset


def find_catalog_skills(query: str = "", min_stars: int = 0) -> dict[str, object]:
    """Search the bundled, dated snapshot by name, repository or topic. The minimum repository star count is inclusive."""
    if type(min_stars) is not int or min_stars < 0:
        raise Invalid("min_stars must be a nonnegative integer")
    catalog = json.loads(asset("examples/skill-catalog.json"))
    terms = unicodedata.normalize("NFKC", query).casefold().split()
    matches = []
    for skill in catalog["skills"]:
        searchable = " ".join((skill["name"], skill["repository"], *skill["topics"])).casefold()
        if skill["stars"] >= min_stars and all(term in searchable for term in terms):
            matches.append(skill)
    return {
        "scope": catalog["scope"],
        "stars_checked_on": catalog["stars_checked_on"],
        "catalog_size": len(catalog["skills"]),
        "matches": matches,
    }
