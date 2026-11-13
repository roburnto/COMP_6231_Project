"""Tests for arrondissement tallies."""

from bixi_pipeline.services.arrondissement_counts import (
    ArrondissementCounts,
    add_arrondissement,
    merge_arrondissements,
    most_frequent,
)


def test_blank_names_are_ignored() -> None:
    """An endpoint with no arrondissement adds nothing."""
    counts: ArrondissementCounts = {}

    add_arrondissement(counts, "1", " Verdun ")
    add_arrondissement(counts, "1", "  ")

    assert counts == {"1": {"Verdun": 1}}


def test_merging_adds_tallies_from_every_task() -> None:
    """Tallies for the same station and name are summed."""
    merged = merge_arrondissements([{"1": {"Verdun": 1}}, {"1": {"Verdun": 2, "LaSalle": 1}}])

    assert merged == {"1": {"Verdun": 3, "LaSalle": 1}}


def test_the_most_frequent_name_wins() -> None:
    """The name with the most endpoints is chosen."""
    assert most_frequent({"Verdun": 2, "LaSalle": 5}) == "LaSalle"


def test_ties_take_the_alphabetically_first_name() -> None:
    """A tie is broken the same way regardless of insertion order."""
    assert most_frequent({"Verdun": 3, "LaSalle": 3}) == "LaSalle"
    assert most_frequent({"LaSalle": 3, "Verdun": 3}) == "LaSalle"
