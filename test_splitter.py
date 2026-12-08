"""Tests for the page-moving rules. Run:  python test_splitter.py   (or pytest)"""
from splitter import group, move_page

PAGES = [0, 1, 2, 3, 4, 5]


def test_move_forward():
    assert move_page(PAGES, set(), 1, 4) == ([0, 2, 3, 1, 4, 5], set())


def test_move_backward():
    assert move_page(PAGES, set(), 4, 1) == ([0, 4, 1, 2, 3, 5], set())


def test_move_to_end_and_to_front():
    assert move_page(PAGES, set(), 0, 6) == ([1, 2, 3, 4, 5, 0], set())
    assert move_page(PAGES, set(), 5, 0) == ([5, 0, 1, 2, 3, 4], set())


def test_no_op_and_out_of_range():
    for src, dst in ((2, 2), (2, 3), (-1, 0), (6, 0), (0, 7)):
        assert move_page(PAGES, {3}, src, dst) == (PAGES, {3})


def test_inputs_are_not_changed():
    pages, cuts = list(PAGES), {3}
    move_page(pages, cuts, 5, 0)
    assert (pages, cuts) == (PAGES, {3})


def test_page_joins_the_file_it_lands_in():
    # files: [0 1 2] [3 4 5]; page 5 dragged in between 0 and 1
    pages, cuts = move_page(PAGES, {3}, 5, 1)
    assert group(pages, cuts) == [[0, 5, 1, 2], [3, 4]]
    # page 0 dragged into the second file
    pages, cuts = move_page(PAGES, {3}, 0, 5)
    assert group(pages, cuts) == [[1, 2], [3, 4, 0, 5]]


def test_dropped_on_a_cut_line_ends_the_file_before_it():
    pages, cuts = move_page(PAGES, {3}, 5, 3)
    assert group(pages, cuts) == [[0, 1, 2, 5], [3, 4]]
    pages, cuts = move_page(PAGES, {3}, 0, 3)
    assert group(pages, cuts) == [[1, 2, 0], [3, 4, 5]]


def test_moving_a_files_first_page_keeps_the_boundary():
    # files: [0 1 2] [3 4 5]; page 3 dragged to the very front
    pages, cuts = move_page(PAGES, {3}, 3, 0)
    assert group(pages, cuts) == [[3, 0, 1, 2], [4, 5]]
    # and to the very end: it joins the last file
    pages, cuts = move_page(PAGES, {3}, 3, 6)
    assert group(pages, cuts) == [[0, 1, 2], [4, 5, 3]]


def test_moving_a_one_page_file_removes_that_file():
    # files: [0 1] [2] [3 4 5]; page 2 dragged to the front
    pages, cuts = move_page(PAGES, {2, 3}, 2, 0)
    assert group(pages, cuts) == [[2, 0, 1], [3, 4, 5]]


def test_moving_the_last_page_of_the_scan_when_it_is_its_own_file():
    pages, cuts = move_page(PAGES, {5}, 5, 2)
    assert group(pages, cuts) == [[0, 1, 5, 2, 3, 4]]


if __name__ == "__main__":
    for name, test in list(globals().items()):
        if name.startswith("test_"):
            test()
            print("ok ", name)
