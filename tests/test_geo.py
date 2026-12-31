import pytest

from jobpipe.geo import job_countries, parse_location


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("San Francisco, CA", {"US"}),
        ("Remote - US", {"US"}),
        ("US-Remote", {"US"}),
        ("Remote, USA", {"US"}),
        ("Indianapolis, IN", {"US"}),
        ("Washington, DC", {"US"}),
        ("Atlanta, Georgia", {"US"}),
        ("Hybrid - Seattle", {"US"}),
        ("Berlin, DE", {"DE"}),
        ("Toronto, CA", {"CA"}),
        ("Bangalore, IN", {"IN"}),
        ("Vancouver, BC", {"CA"}),
        ("Paris, France", {"FR"}),
        ("Remote (EMEA)", {"XX"}),
        ("Remote", set()),
        ("", set()),
        ("London, United Kingdom; New York, NY", {"GB", "US"}),
    ],
)
def test_job_countries_text(text: str, expected: set[str]) -> None:
    assert job_countries([text]) == expected


def test_structured_hints_win() -> None:
    assert job_countries(["Remote"], ["US"]) == {"US"}
    assert job_countries([], ["United States"]) == {"US"}
    assert job_countries([], ["Canada"]) == {"CA"}


@pytest.mark.parametrize(
    ("loc", "hint", "expected"),
    [
        ("San Francisco, CA", None, ("US", "CA", "San Francisco", None)),
        ("New York, New York, United States", None, ("US", "NY", "New York", None)),
        ("Remote - US", None, ("US", None, None, "remote")),
        ("Hybrid - Austin, TX", None, ("US", "TX", "Austin", "hybrid")),
        ("NYC", None, ("US", "NY", "New York", None)),
        ("Seattle", None, ("US", "WA", "Seattle", None)),
        ("London, United Kingdom", None, ("GB", None, "London", None)),
        ("Remote", "US", ("US", None, None, "remote")),
        ("", None, (None, None, None, None)),
        ("Texas", None, ("US", "TX", None, None)),
    ],
)
def test_parse_location(loc: str, hint: str | None, expected: tuple[object, ...]) -> None:
    p = parse_location(loc, hint)
    assert (p.country_code, p.state_code, p.city, p.remote_text) == expected


@pytest.mark.parametrize("loc", ["-", " / ", ";", "|", "—", "  "])
def test_parse_location_separator_only(loc: str) -> None:
    p = parse_location(loc)
    assert (p.country_code, p.state_code, p.city) == (None, None, None)


@pytest.mark.parametrize(
    ("country", "places"),
    [
        # two letters after a foreign city are its country, after a city of the US its state
        ("DE", ["Stuttgart, DE", "Hybrid - Stuttgart, DE"]),
        ("IL", ["Tel-Aviv, IL", "Ramat Gan, IL"]),
        ("IN", ["Kochi, IN", "Jaipur, IN"]),
        ("CO", ["Cali, CO", "Cartagena, CO"]),
        ("US", ["Newark, DE", "Fort Wayne, IN", "Denver, CO", "Bentonville, AR", "Ontario, CA",
                "New Brunswick, NJ", "Vancouver, WA", "Victoria, TX", "New England",
                "Buffalo, NY; Toronto, ON"]),
        ("CA", ["Mississauga, ON, CA", "Markham, Ontario, CA", "Kirkland, Quebec", "London, ON",
                "Victoria, British Columbia, CA", "New Brunswick, Canada", "Halifax, NS",
                "Remote - Ontario", "Toronto, ON; Buffalo, NY"]),
        ("AU", ["Sydney, New South Wales, Australia", "Sydney, NSW"]),
        ("GB", ["Swansea, Wales"]),
        ("MA", ["Casablanca, MA"]),
    ],
)  # fmt: skip
def test_a_code_is_read_with_its_city(country: str, places: list[str]) -> None:
    assert {p: parse_location(p).country_code for p in places} == dict.fromkeys(places, country)


@pytest.mark.parametrize(
    ("text", "state", "city"),
    [
        # What stands after the state hid the state and the city (D-030).
        ("Red Oak, TX.", "TX", "Red Oak"),
        ("Dublin, CA (HQ)", "CA", "Dublin"),
        ("Meridian, ID 83642", "ID", "Meridian"),
        ("Arvada, CO - US", "CO", "Arvada"),
        ("Hayward, CA -  Onsite", "CA", "Hayward"),
        ("Washington, DC - Top Secret clearance required", "DC", "Washington"),
        ("Bellevue, NE - Top Secret clearance required", "NE", "Bellevue"),
        ("US | Illinois | Chicago", "IL", "Chicago"),
        ("Colorado, USA", "CO", None),
        ("Allentown, Pennsylvania, United States of America", "PA", "Allentown"),
        # New York alone is the city, as before.
        ("New York - Hybrid", "NY", "New York"),
        ("New York HQ", "NY", "New York"),
        ("Washington - Hybrid", None, None),
        # One city has one name.
        ("New York City, NY", "NY", "New York"),
        ("NYC, NY", "NY", "New York"),
        ("Washington DC", "DC", "Washington"),
        # Of several cities the first one named, not the first one of our table.
        ("San Francisco, New York City", "CA", "San Francisco"),
        ("Seattle, San Francisco", "WA", "Seattle"),
        # The state is the one of the city that is named first.
        ("San Francisco, New York", "CA", "San Francisco"),
        ("Chicago, New York", "IL", "Chicago"),
        ("Washington DC, New York or San Francisco", "DC", "Washington"),
        ("NYC, LA", "NY", "New York"),
        ("Albany, New York", "NY", "Albany"),
        ("Vancouver, Washington", "WA", "Vancouver"),
        ("New York, New York", "NY", "New York"),
        ("Shreveport, LA", "LA", "Shreveport"),
        # A city abroad and a city here, and the board says the US.
        ("London, New York", "NY", "New York"),
        ("South San Francisco", "CA", "South San Francisco"),
    ],
)
def test_the_place_that_the_board_wrote_is_read(
    text: str, state: str | None, city: str | None
) -> None:
    p = parse_location(text, "US")
    assert (p.country_code, p.state_code, p.city) == ("US", state, city)


@pytest.mark.parametrize(
    ("text", "state", "city"),
    [
        ("Remote - San Francisco, New York City", "NY", "New York"),
        ("Remote - San Francisco, New York", "NY", "San Francisco"),
        ("Remote - Washington DC", "DC", "Washington Dc"),
        ("Remote - New York City, NY", "NY", "New York City"),
        ("Dublin, CA (Remote)", "CA", "Dublin"),
        ("Remote, Arvada, CO - US", None, None),
    ],
)
def test_the_places_of_remote_jobs_are_read_as_before(
    text: str, state: str | None, city: str | None
) -> None:
    """They have a decision of their own (D-029)."""
    p = parse_location(text, "US")
    assert (p.country_code, p.state_code, p.city) == ("US", state, city)
