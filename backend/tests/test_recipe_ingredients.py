"""The vision model falls back to naming food GROUPS when it cannot read a
shelf, which is how a pantry with no meat ended up with meat recipes. The
prompt asks for specific names; these cover the code that enforces it."""
from app.api.v1.health_ai import _specific_ingredients


def test_group_words_are_dropped():
    raw = [{"name": "meat"}, {"name": "Dairy"}, {"name": "tins"}, {"name": "canned goods"}, {"name": "produce"}]
    assert _specific_ingredients(raw) == []


def test_specific_foods_are_kept_with_their_amounts():
    raw = [{"name": "basmati rice", "amount": "1 jar"}, {"name": "peanut butter", "amount": "half a jar"}]
    out = _specific_ingredients(raw)
    assert [i["name"] for i in out] == ["basmati rice", "peanut butter"]
    assert out[0]["amount"] == "1 jar"


def test_a_specific_food_is_kept_even_when_a_group_word_is_inside_it():
    # "tinned tomatoes" names a food; only the bare group word is rejected
    raw = [{"name": "tinned tomatoes"}, {"name": "tins"}, {"name": "goat meat"}, {"name": "meat"}]
    assert [i["name"] for i in _specific_ingredients(raw)] == ["tinned tomatoes", "goat meat"]


def test_duplicates_including_plurals_are_collapsed():
    raw = [{"name": "Onion"}, {"name": "onions"}, {"name": "ONION"}, {"name": "tomato"}]
    assert [i["name"] for i in _specific_ingredients(raw)] == ["Onion", "tomato"]


def test_blank_and_malformed_entries_are_ignored():
    raw = [{"name": "   "}, {"name": None}, {}, {"name": "lentils"}]
    assert [i["name"] for i in _specific_ingredients(raw)] == ["lentils"]


def test_everything_being_a_group_word_yields_an_empty_list_not_a_crash():
    # The endpoint then reports that nothing could be identified, and the
    # member can type what they actually have - better than inventing meat.
    assert _specific_ingredients([{"name": "snacks"}, {"name": "staples"}]) == []
