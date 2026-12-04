"""The PDF egress audit matches each discovery request to its window by content, in any arrival order (SPEC-072)."""

import threading

import pytest

from section_egress_audit import DiscoveryWindows

PAGES = ["First page text.", "Second page text.", "Third page text.", "Fourth page text."]
NATIVE = "\n\n".join(PAGES)


def rows(*texts):
    return [{"candidate": index, "text": text} for index, text in enumerate(texts, 1)]


def window(first, last):
    """The rows of a window of whole pages `first`..`last`, the separator carried by the earlier page's row."""
    texts = [page + ("\n\n" if number < len(PAGES) - 1 else "") for number, page in enumerate(PAGES)]
    return rows(*texts[first:last + 1])


def test_windows_that_arrive_out_of_order_are_matched_by_their_content():
    audit = DiscoveryWindows(NATIVE)
    third = audit.match(window(2, 3))
    first = audit.match(window(0, 0))
    second = audit.match(window(1, 1))
    assert first == {1: 0} and second == {1: len(PAGES[0]) + 2}
    assert third == {1: NATIVE.index(PAGES[2]), 2: NATIVE.index(PAGES[3])}
    assert audit.complete()


def test_the_windows_do_not_tile_the_text_until_every_one_has_been_seen():
    audit = DiscoveryWindows(NATIVE)
    audit.match(window(0, 1))
    assert not audit.complete()
    audit.match(window(3, 3))
    assert not audit.complete()
    audit.match(window(2, 2))
    assert audit.complete()


def test_a_request_not_in_the_native_text_or_sent_twice_is_refused():
    audit = DiscoveryWindows(NATIVE)
    with pytest.raises(AssertionError):
        audit.match(rows("Text that the PDF never held."))
    audit.match(window(1, 1))
    with pytest.raises(AssertionError):
        audit.match(window(1, 1))


def test_a_repeated_text_takes_its_places_one_by_one():
    audit = DiscoveryWindows("Same.\n\nSame.")
    assert audit.match(rows("Same.")) == {1: 0}
    assert audit.match(rows("Same.")) == {1: 7}
    with pytest.raises(AssertionError):
        audit.match(rows("Same."))


def test_requests_from_several_threads_each_take_their_own_place():
    audit = DiscoveryWindows(NATIVE)
    found, failures = {}, []

    def ask(number):
        try:
            found[number] = audit.match(window(number, number))
        except Exception as error:  # pragma: no cover - reported below
            failures.append(error)

    threads = [threading.Thread(target=ask, args=(number,)) for number in reversed(range(len(PAGES)))]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert not failures and audit.complete()
    assert [found[number][1] for number in range(len(PAGES))] == [NATIVE.index(page) for page in PAGES]
