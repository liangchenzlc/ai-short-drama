import pytest

from tests.unit.standard.storyboard.test_episode_storyboard import exercise_episode_crud

pytestmark = pytest.mark.integration


def test_episode_crud_uses_real_mysql_order_constraints(db_session):
    exercise_episode_crud(db_session)
