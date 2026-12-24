"""SPEC-117 parts 2 and 4 (AC-4, AC-5 without the worker): the mapping of locations to the original's points, the label
of a scan from which no text could be read, and its single count. No worker, no model, no PDF: the records are the
shapes `render_office` returns."""

import copy
from types import SimpleNamespace

import pytest

from memory_os import not_run
from memory_os.converters import docling_comparison as cmp
from memory_os.converters import docling_office_trial as office
from memory_os.fragment_metadata import _address
from memory_os.harness_structured import publication_map

# An A3 page (842 x 1191 pt) read as a copy of 643.1 x 909.7 pt: factor 0.764.
ORIGINAL = (842.0, 1191.0)
COPY = (643.288, 909.924)
RATIO = (ORIGINAL[0] / COPY[0], ORIGINAL[1] / COPY[1])
SCALED = [dict(page=2, factor=0.764, width=ORIGINAL[0], height=ORIGINAL[1], copy_width=COPY[0], copy_height=COPY[1])]


def box(left, top, right, bottom, origin="TOPLEFT"):
    return {"l": left, "t": top, "r": right, "b": bottom, "coord_origin": origin}


def sized(location, width=COPY[0], height=COPY[1]):
    return location | {"page_width": width, "page_height": height}


def records():
    """What `render_office` returns for the copy: a paragraph, a table, a list with members (two of them with a page
    size, as Granite's), a heading over two regions, a picture and its slot sharing one box, and a page not scaled."""
    shared = box(0, 0, COPY[0], COPY[1])
    picture = {"id": "full-page-scan:2", "kind": "picture", "start_byte": 0, "end_byte": 9,
               "location": sized({"page": 2, "bbox": shared, "picture": 1, "supplement": "full-page-scan"})}
    slot = {"page": 2, "bbox": shared, "picture": 1}
    items = [
        {"id": "#/texts/0", "kind": "paragraph", "location": sized({"page": 2, "bbox": box(60, 40, 300, 90)})},
        {"id": "#/tables/0", "kind": "table", "location": sized({"page": 2, "bbox": box(60, 700, 500, 400, "BOTTOMLEFT")})},
        {"id": "#/texts/1", "kind": "list", "location": sized({"page": 2, "bbox": box(10, 100, 200, 200), "members": [
            {"page": 2, "bbox": box(10, 100, 200, 130), "id": "#/texts/2", "marker": "-", "ordered": False},
            sized({"page": 2, "bbox": box(10, 140, 200, 170), "id": "granite:2:3", "marker": "-", "ordered": False}),
        ]})},
        {"id": "#/texts/4", "kind": "heading", "location": sized({
            "page": 2, "bbox": box(5, 5, 100, 30),
            "regions": [{"page": 2, "bbox": box(5, 5, 100, 30)}, {"page": 2, "bbox": box(5, 900, 100, 925)}]})},
        picture,
        {"id": "#/texts/9", "kind": "paragraph", "location": {"page": 1, "bbox": box(1, 2, 3, 4), "page_width": 595, "page_height": 842}},
    ]
    return items, [slot]


def admission(slots, scaled=SCALED):
    return SimpleNamespace(pictures=slots, scaled=scaled)


def metrics():
    return {"ocr_regions": [{"page": 2, "bbox": box(60, 40, 300, 90), "text": "x"},
                            {"page": 1, "bbox": box(1, 2, 3, 4), "text": "y"}],
            "losses": [{"page": 2, "reason": "scan-text-unavailable"},
                       {"item": "#/pictures/0", "reason": "image-unavailable", "page": 2, "bbox": box(0, 0, 100, 100),
                        "regions": [{"page": 2, "bbox": box(0, 0, 100, 100)}]},
                       {"item": "#/pictures/1", "reason": "image-unavailable"}]}


def mapped():
    items, slots = records()
    before = copy.deepcopy((items, slots, metrics()))
    after_metrics = metrics()
    office.to_original_points(admission(slots), items, after_metrics)
    return before, (items, slots, after_metrics)


def expect(value, ratio, high):
    return pytest.approx(min(max(value * ratio, 0.0), high), abs=0.01)


def check_box(old, new, page=ORIGINAL):
    assert new["l"] == expect(old["l"], RATIO[0], page[0]) and new["r"] == expect(old["r"], RATIO[0], page[0])
    assert new["t"] == expect(old["t"], RATIO[1], page[1]) and new["b"] == expect(old["b"], RATIO[1], page[1])
    assert new["coord_origin"] == old["coord_origin"]
    assert 0 <= new["l"] < new["r"] <= page[0] and 0 <= min(new["t"], new["b"]) < max(new["t"], new["b"]) <= page[1]


def test_every_box_field_of_a_scaled_page_is_the_copys_box_times_the_ratio_of_its_axis():
    (items, slots, ms), (new_items, new_slots, new_ms) = mapped()
    for old, new in zip(items, new_items):
        if old["location"]["page"] != 2:
            continue
        check_box(old["location"]["bbox"], new["location"]["bbox"])
        for key in ("regions", "members"):
            for old_part, new_part in zip(old["location"].get(key, []), new["location"].get(key, [])):
                check_box(old_part["bbox"], new_part["bbox"])
    check_box(slots[0]["bbox"], new_slots[0]["bbox"])
    for old, new in zip(ms["ocr_regions"], new_ms["ocr_regions"]):
        if old["page"] == 2:
            check_box(old["bbox"], new["bbox"])
    check_box(ms["losses"][1]["bbox"], new_ms["losses"][1]["bbox"])
    check_box(ms["losses"][1]["regions"][0]["bbox"], new_ms["losses"][1]["regions"][0]["bbox"])
    assert new_ms["losses"][0] == ms["losses"][0] and new_ms["losses"][2] == ms["losses"][2]


def test_every_page_size_on_a_scaled_page_is_the_originals_members_included():
    _, (items, slots, _) = mapped()
    for item in items[:-1]:
        assert (item["location"]["page_width"], item["location"]["page_height"]) == ORIGINAL
    members = items[2]["location"]["members"]
    assert "page_width" not in members[0]
    assert (members[1]["page_width"], members[1]["page_height"]) == ORIGINAL
    assert [item["location"]["page"] for item in items] == [2, 2, 2, 2, 2, 1]


def test_a_picture_slots_box_is_shared_with_its_item_and_mapped_once():
    # a figure that does not cover the page: a second mapping would not be hidden by the clamp
    figure = box(60, 40, 300, 90)
    item = {"id": "#/pictures/0", "kind": "picture", "start_byte": 0, "end_byte": 9,
            "location": sized({"page": 2, "bbox": figure, "picture": 1})}
    slot = {"page": 2, "bbox": figure, "picture": 1}
    office.to_original_points(admission([slot]), [item], {})
    assert item["location"]["bbox"] is slot["bbox"]
    assert slot["bbox"]["l"] == pytest.approx(60 * RATIO[0], abs=0.01) and slot["bbox"]["r"] == pytest.approx(300 * RATIO[0], abs=0.01)
    assert slot["bbox"]["t"] == pytest.approx(40 * RATIO[1], abs=0.01) and slot["bbox"]["b"] == pytest.approx(90 * RATIO[1], abs=0.01)
    assert slot["bbox"]["r"] < ORIGINAL[0] / 2          # a double mapping would reach 300 * RATIO**2 = 540 or more


def test_an_item_that_starts_on_a_page_not_scaled_has_its_region_and_member_on_a_scaled_page_mapped_by_their_own_page():
    # a paragraph merged across a page break (regions) and a list that goes on (members): page 1 is A4, page 2 is A3
    paragraph = {"id": "#/texts/0", "kind": "paragraph", "location": {
        "page": 1, "bbox": box(10, 700, 500, 800), "page_width": 595, "page_height": 842,
        "regions": [{"page": 1, "bbox": box(10, 700, 500, 800)}, {"page": 2, "bbox": box(10, 10, 200, 40)}]}}
    listing = {"id": "#/texts/1", "kind": "list", "location": {
        "page": 1, "bbox": box(10, 600, 300, 690), "members": [
            {"page": 1, "bbox": box(10, 600, 300, 650), "id": "#/texts/2"},
            {"page": 2, "bbox": box(20, 20, 250, 60), "id": "#/texts/3", "page_width": COPY[0], "page_height": COPY[1]}]}}
    office.to_original_points(admission([]), [paragraph, listing], {})
    assert paragraph["location"]["bbox"] == box(10, 700, 500, 800)           # page 1 is not scaled
    assert paragraph["location"]["page_width"] == 595
    on_a3 = paragraph["location"]["regions"][1]["bbox"]
    assert (on_a3["l"], on_a3["t"], on_a3["r"], on_a3["b"]) == pytest.approx(
        (10 * RATIO[0], 10 * RATIO[1], 200 * RATIO[0], 40 * RATIO[1]), abs=0.01)
    assert paragraph["location"]["regions"][0]["bbox"] == box(10, 700, 500, 800)
    members = listing["location"]["members"]
    assert members[0]["bbox"] == box(10, 600, 300, 650)
    assert (members[1]["bbox"]["l"], members[1]["bbox"]["b"]) == pytest.approx((20 * RATIO[0], 60 * RATIO[1]), abs=0.01)
    assert (members[1]["page_width"], members[1]["page_height"]) == ORIGINAL


def test_a_page_not_scaled_keeps_its_boxes_exactly_and_a_file_with_no_scaled_page_is_untouched():
    (items, _, _), (new_items, _, _) = mapped()
    assert new_items[5] == items[5]
    items, slots = records()
    snapshot = copy.deepcopy((items, slots, metrics()))
    office.to_original_points(admission(slots, scaled=[]), items, snapshot[2])
    assert (items, slots) == records()
    office.to_original_points(SimpleNamespace(pictures=slots), items, snapshot[2])


def test_a_coordinate_that_passes_the_page_is_clamped_to_the_original_page():
    items = [{"id": "x", "kind": "paragraph", "location": sized({"page": 2, "bbox": box(0, 0, COPY[0] + 0.5, COPY[1] + 0.5)})}]
    office.to_original_points(admission([]), items, {})
    bbox = items[0]["location"]["bbox"]
    assert bbox["r"] == ORIGINAL[0] and bbox["b"] == ORIGINAL[1]


def test_search_keeps_the_notes_locations_once_the_boxes_are_the_originals():
    items, slots = records()
    before = publication_map({"kind": "pdf", "items": copy.deepcopy(items)})["items"]
    assert all(_address(item["location"], None).get("bbox") is not None for item in before if item["location"]["page"] == 1)
    # In the copy's points beside the original's page size the box is refused (it would pass the page's edge) only
    # for the page-wide scan; mapped, every box fits the page it is published with.
    office.to_original_points(admission(slots), items, {})
    for item in publication_map({"kind": "pdf", "items": items})["items"]:
        address = _address(item["location"], None)
        assert address is not None and address["bbox"]["page_width"] == (842.0 if item["location"]["page"] == 2 else 595)


# ---- AC-5: the label ----

def scan(page=1, picture=1, text="Full-page scan · page 1"):
    return {"id": f"full-page-scan:{page}", "kind": "picture", "text": text,
            "location": {"page": page, "picture": picture, "bbox": box(0, 0, 595, 842)}}


def paragraph(page, text="Read text."):
    return {"id": f"#/texts/{page}", "kind": "paragraph", "text": text, "location": {"page": page}}


def outcomes(*pairs, scaled=()):
    return SimpleNamespace(pictures=[{"picture": number, "outcome": outcome} for number, outcome in pairs],
                           scaled=list(scaled))


def test_a_scan_whose_page_has_no_text_says_no_text_could_be_read_and_one_with_text_keeps_its_label():
    items = [scan(1, 1), scan(2, 2, "Full-page scan · page 2"), paragraph(2)]
    kept, _, _ = office.keep_one_reading(items, "pdf", outcomes((1, "model_not_configured"), (2, "model_not_configured")))
    labels = {item["location"]["page"]: item["text"] for item in kept if item["kind"] == "picture"}
    assert labels[1] == "No text could be read from the scan on page 1."
    assert labels[2] == "Full-page scan · page 2"


def test_a_scaled_scan_with_no_text_also_says_the_percent_it_was_read_at_half_up():
    scaled = [dict(page=1, factor=0.765, width=842, height=1191, copy_width=644, copy_height=911)]
    kept, _, _ = office.keep_one_reading([scan(1, 1)], "pdf", outcomes((1, "model_not_configured"), scaled=scaled))
    assert kept[0]["text"] == "No text could be read from the scan on page 1. The page was read at 77 % of its size."
    scaled[0]["factor"] = 0.552
    kept, _, _ = office.keep_one_reading([scan(1, 1)], "pdf", outcomes((1, "visual_unread"), scaled=scaled))
    assert "read at 55 % of its size" in kept[0]["text"]
    # a page that was scaled never says it was read at its full size
    scaled[0]["factor"] = 0.999
    kept, _, _ = office.keep_one_reading([scan(1, 1)], "pdf", outcomes((1, "visual_unread"), scaled=scaled))
    assert "read at 99 % of its size" in kept[0]["text"] and "100" not in kept[0]["text"]


def test_a_scan_the_page_model_read_keeps_its_label_and_a_partly_read_page_is_not_marked():
    kept, _, _ = office.keep_one_reading([scan(1, 1)], "pdf", outcomes((1, "read")))
    assert kept[0]["text"] == "Full-page scan · page 1"
    kept, _, _ = office.keep_one_reading([scan(1, 1), paragraph(1, "One line only.")], "pdf",
                                         outcomes((1, "model_not_configured")))
    assert kept[0]["text"] == "Full-page scan · page 1"


def test_a_second_call_after_a_granite_failure_sets_the_same_label_and_changes_nothing_more():
    reading = SimpleNamespace(ids=["granite:1:1"], items=[paragraph(1, "Granite text.") | {"id": "granite:1:1"}],
                              ordinal=1, outcome="read")
    admitted = outcomes((1, "model_not_configured"))
    items = [scan(1, 1)]
    first, _, _ = office.keep_one_reading(items, "pdf", admitted, {1: reading})
    assert first[0]["text"] == "Full-page scan · page 1"          # Granite read it: the page has text
    second, _, _ = office.keep_one_reading(items, "pdf", admitted, {})
    again, _, _ = office.keep_one_reading(items, "pdf", admitted, {})
    assert second[0]["text"] == again[0]["text"] == "No text could be read from the scan on page 1."


# ---- AC-5: the count ----

class Counted:
    default = True


def counted(items, slots, unread, kind="pdf", trial=Counted):
    with not_run.collecting() as ledger:
        no_text = office.scans_without_text(items, slots)
        cmp.note_unread_crops(trial, kind, unread, no_text)
    return dict(ledger)


def test_a_page_with_no_text_is_counted_once_and_keeps_the_reason_of_a_setting():
    items = [scan(1, 1), scan(2, 2), paragraph(2)]
    slots = outcomes((1, "model_not_configured"), (2, "model_not_configured"))
    # a setting's reason stays: no model has looked at the page (SPEC-339)
    assert counted(items, slots, {1: "model_not_configured", 2: "model_not_configured"}) == {"model_not_configured": 2}


def test_a_rule_that_refused_a_page_keeps_its_reason_and_an_abstention_is_counted_when_nothing_read_the_page():
    items = [scan(1, 1), scan(2, 2)]
    slots = outcomes((1, "egress_not_allowed"), (2, "model_abstained"))
    assert counted(items, slots, {1: "egress_not_allowed", 2: "model_abstained"}) == {"egress_not_allowed": 1, "no_ocr": 1}


def test_a_scan_with_text_keeps_its_reason_and_a_picture_that_is_not_a_scan_keeps_its_own():
    figure = {"id": "#/pictures/0", "kind": "picture", "text": "Picture", "location": {"page": 1, "picture": 3}}
    items = [scan(1, 1), paragraph(1), figure]
    slots = outcomes((1, "model_budget"), (3, "picture_budget"))
    assert counted(items, slots, {1: "model_budget", 3: "model_not_configured"}) == {"model_budget": 1,
                                                                                    "model_not_configured": 1}


def test_a_scan_the_page_model_read_is_not_counted_and_a_run_outside_the_default_route_counts_nothing():
    items = [scan(1, 1)]
    slots = outcomes((1, "read"))
    assert counted(items, slots, {}) == {}
    off = SimpleNamespace(default=False)
    assert counted([scan(1, 1)], outcomes((1, "model_not_configured")), {1: "model_not_configured"}, trial=off) == {}
    assert counted([scan(1, 1)], outcomes((1, "model_not_configured")), {1: "model_not_configured"}, kind="docx") == {}
