"""The dataset must fit our tables before we load it."""

from sqlalchemy.dialects import postgresql
from sqlalchemy.schema import CreateTable

from app.models import VEG_TYPES, Base, Dish, Restaurant
from scripts.seed import load


def test_fields_match_the_tables():
    for model, name in ((Restaurant, "restaurants"), (Dish, "dishes")):
        columns = set(model.__table__.columns.keys())
        assert all(set(row) == columns for row in load(name))


def test_values_are_what_the_code_expects():
    restaurants, dishes = load("restaurants"), load("dishes")
    assert (len(restaurants), len(dishes)) == (120, 3000)
    assert {dish["veg_type"] for dish in dishes} == set(VEG_TYPES)
    assert {dish["spice_level"] for dish in dishes} == {0, 1, 2, 3, 4, 5}
    assert all(dish["veg_type"] == "veg" for dish in dishes if dish["jain_friendly"])


def test_tables_are_valid_postgres():
    for table in Base.metadata.sorted_tables:
        assert str(CreateTable(table).compile(dialect=postgresql.dialect()))
