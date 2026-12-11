import math

import pytest

from eval_trails import same_category_steps, shape


def at(degrees):
    r = math.radians(degrees)
    return [math.cos(r), math.sin(r)]


def test_related_but_distinct_step_is_neither_drift_nor_repeat():
    # cos 35° ≈ 0.82: above the 0.70 drift floor, below the 0.85 repeat ceiling.
    drift_min, echo_max, start_end, off, rep = shape([at(0), at(35)])
    assert drift_min == echo_max == start_end == pytest.approx(math.cos(math.radians(35)))
    assert (off, rep) == (0, 0)


def test_centroid_is_of_all_earlier_steps():
    drift_min, *_ = shape([at(0), at(20), at(40)])
    assert drift_min == pytest.approx(math.cos(math.radians(30)))  # 40° vs centroid of 0° and 20°


def test_off_topic_and_repeated_steps_are_counted():
    # 90° is unrelated to everything before it; 91° nearly repeats it.
    _, echo_max, _, off, rep = shape([at(0), at(10), at(90), at(91)])
    assert off == 2  # 90° and 91° are both far from the centroid of everything before them
    assert rep >= 2  # 10° repeats 0°, 91° repeats 90°
    assert echo_max == pytest.approx(math.cos(math.radians(1)))


def test_same_category_steps_counts_consecutive_pairs_only():
    assert same_category_steps(["singer", "album", "album", "song", "album", "album", "album"]) == 3
    assert same_category_steps([None, None, "album"]) == 0  # unknown is never a match
