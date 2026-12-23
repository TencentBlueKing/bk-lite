from apps.core.openapi.team_choice import choose_active_team


def test_single_team_is_used_when_no_choice():
    assert choose_active_team([4]) == 4


def test_multiple_teams_need_an_explicit_member():
    assert choose_active_team([1, 4]) is None
    assert choose_active_team([1, 4], 4) == 4
    assert choose_active_team([1, 4], 9) is None


def test_non_positive_ids_are_ignored():
    assert choose_active_team([0, "x", 8]) == 8
