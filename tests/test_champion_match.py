from screens import match_champion

NAMES = [
    "Aatrox", "Ahri", "Akali", "Aurelion Sol", "Cho'Gath", "Dr. Mundo", "Jarvan IV",
    "Kai'Sa", "Lucian", "Lux", "Master Yi", "Miss Fortune", "Nunu & Willump",
    "Twisted Fate",
]


def test_ignores_case_and_punctuation():
    assert match_champion("KAISA", NAMES) == "Kai'Sa"
    assert match_champion("chogath", NAMES) == "Cho'Gath"
    assert match_champion("dr mundo", NAMES) == "Dr. Mundo"


def test_prefers_the_shortest_name_that_starts_with_the_text():
    assert match_champion("a", NAMES) == "Ahri"
    assert match_champion("lu", NAMES) == "Lux"
    assert match_champion("luc", NAMES) == "Lucian"


def test_finds_words_initials_nicknames_and_letters_in_order():
    assert match_champion("fortune", NAMES) == "Miss Fortune"
    assert match_champion("yi", NAMES) == "Master Yi"
    assert match_champion("mf", NAMES) == "Miss Fortune"
    assert match_champion("tf", NAMES) == "Twisted Fate"
    assert match_champion("j4", NAMES) == "Jarvan IV"
    assert match_champion("asol", NAMES) == "Aurelion Sol"


def test_returns_none_without_a_match():
    assert match_champion("", NAMES) is None
    assert match_champion("zzz", NAMES) is None
