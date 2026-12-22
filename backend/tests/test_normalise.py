import pytest

from app.services.normalise import normalise_allergens, normalise_city, normalise_diet


@pytest.mark.parametrize(
    "given, expected",
    [
        (["peanut"], ["peanut"]),
        (["Peanuts"], ["peanut"]),
        (["tree_nut"], ["tree_nut"]),
        (["tree nuts"], ["tree_nut"]),
        (["Tree-Nut free"], ["tree_nut"]),
        (["nuts"], ["peanut", "tree_nut"]),
        (["nut free"], ["peanut", "tree_nut"]),
        (["cashews"], ["tree_nut"]),
        (["gluten free"], ["gluten"]),
        (["lactose intolerant"], ["dairy"]),
        (["allergic to milk"], ["dairy"]),
        (["eggs"], ["egg"]),
        (["soya"], ["soy"]),
        (["shell fish"], ["shellfish"]),
        (["prawns"], ["shellfish"]),
        (["peanut butter"], ["dairy", "peanut"]),  # stricter than needed, and safe
        ("peanut, dairy; egg", ["dairy", "egg", "peanut"]),
        (["fish"], ["fish"]),  # no dataset label: kept, never turned into shellfish
        (["seafood"], ["fish", "shellfish"]),
        (["sesame"], ["sesame"]),
        (["coconut"], ["coconut"]),  # contains "nut" but isn't one
        # One entry that names several. The first of these once lost the peanut.
        (["peanut, dairy"], ["dairy", "peanut"]),
        (["tree nuts, peanuts"], ["peanut", "tree_nut"]),
        (["fish and shellfish"], ["fish", "shellfish"]),
        (["sesame and peanut"], ["peanut", "sesame"]),
        (["milk/eggs", "soy|wheat"], ["dairy", "egg", "gluten", "soy"]),
        (["peanut&soy"], ["peanut", "soy"]),
        (["peanuts:"], ["peanut"]),
        (["peanuts?"], ["peanut"]),
        (["TreeNuts"], ["tree_nut"]),
        (["crustaceans"], ["shellfish"]),
        (["cashewnuts"], ["tree_nut"]),
        (["anda", "doodh"], ["dairy", "egg"]),
        (["severe peanut allergy"], ["peanut"]),
        (["no known allergies"], []),
        (["not applicable"], []),
        (["none"], []),
        (["No allergies"], []),
        (["N/A"], []),
        ([""], []),
        ([], []),
        (None, []),
    ],
)
def test_allergens(given, expected):
    assert normalise_allergens(given) == expected


@pytest.mark.parametrize("bad", [5, {"peanut": True}, [1], [None], ["a\x00"], ["\ud800"], ["x" * 201], ["soy"] * 31])
def test_allergens_of_the_wrong_type_are_refused(bad):
    with pytest.raises(ValueError):
        normalise_allergens(bad)


def test_cities():
    assert normalise_city(" bengaluru ") == normalise_city("Bangalore") == "Bengaluru"
    assert normalise_city("NEW  DELHI") == "Delhi"
    with pytest.raises(ValueError, match="Kolkata"):
        normalise_city("Kolkata")


def test_diets():
    assert normalise_diet("Vegetarian") == "veg"
    assert normalise_diet("NON-VEG") == normalise_diet("non_veg") == "nonveg"
    for unknown in ("vegan", "", None):
        with pytest.raises(ValueError):
            normalise_diet(unknown)
