"""Тесты генератора забавных названий конфигов."""

from core.names import (
    ADJECTIVES,
    NOUNS,
    generate_config_name,
    generate_unique_config_name,
)


def test_generated_name_is_adjective_and_noun():
    adjective, noun = generate_config_name().split(" ")

    assert adjective in ADJECTIVES
    assert noun in NOUNS


def test_unique_name_avoids_existing(mocker):
    mocker.patch("core.names.random.choice", side_effect=[ADJECTIVES[0], NOUNS[0]])
    taken = f"{ADJECTIVES[0]} {NOUNS[0]}"

    assert generate_unique_config_name([taken]) == f"{taken} 2"


def test_unique_name_ignores_case(mocker):
    mocker.patch("core.names.random.choice", side_effect=[ADJECTIVES[0], NOUNS[0]])
    taken = f"{ADJECTIVES[0]} {NOUNS[0]}"

    assert generate_unique_config_name([taken.upper()]) == f"{taken} 2"


def test_unique_name_skips_taken_numbers(mocker):
    mocker.patch("core.names.random.choice", side_effect=[ADJECTIVES[0], NOUNS[0]])
    taken = f"{ADJECTIVES[0]} {NOUNS[0]}"

    existing = [taken, f"{taken} 2"]

    assert generate_unique_config_name(existing) == f"{taken} 3"


def test_unique_name_without_conflicts_has_no_suffix():
    name = generate_unique_config_name([])

    assert len(name.split(" ")) == 2
    assert not name.rsplit(" ", 1)[-1].isdigit()
