"""Bounded PDFium page-object inspection and rectangle coverage."""

from ctypes import c_float, c_int, c_uint, c_void_p, cast
from dataclasses import dataclass, field
from math import isfinite

from pypdfium2 import raw


MAX_OBJECTS = 10_000
MAX_FORM_DEPTH = 16
MAX_CLIP_SEGMENTS = 20_000
MAX_PATH_SEGMENTS = 200_000
Box = tuple[float, float, float, float]
Matrix = tuple[float, float, float, float, float, float]
_IDENTITY: Matrix = (1, 0, 0, 1, 0, 0)


class InspectionLimit(Exception):
    """The page inspection did not establish visibility."""


def area(box: Box) -> float:
    left, bottom, right, top = box
    return max(0, right - left) * max(0, top - bottom)


def overlap(first: Box, second: Box) -> Box:
    return (max(first[0], second[0]), max(first[1], second[1]),
            min(first[2], second[2]), min(first[3], second[3]))


def contains(outer: Box, inner: Box, tolerance: float = 0) -> bool:
    return (outer[0] - tolerance <= inner[0] and outer[1] - tolerance <= inner[1]
            and outer[2] + tolerance >= inner[2] and outer[3] + tolerance >= inner[3])


def _matrix(obj) -> Matrix:
    matrix = raw.FS_MATRIX()
    if not raw.FPDFPageObj_GetMatrix(obj, matrix):
        raise InspectionLimit("object_matrix")
    return matrix.a, matrix.b, matrix.c, matrix.d, matrix.e, matrix.f


def _compose(outer: Matrix, inner: Matrix) -> Matrix:
    a, b, c, d, e, f = outer
    g, h, i, j, k, m = inner
    return (a*g + c*h, b*g + d*h, a*i + c*j, b*i + d*j,
            a*k + c*m + e, b*k + d*m + f)


def _transform(points, matrix: Matrix) -> Box:
    a, b, c, d, e, f = matrix
    transformed = [(a*x + c*y + e, b*x + d*y + f) for x, y in points]
    xs, ys = zip(*transformed)
    result = min(xs), min(ys), max(xs), max(ys)
    if not all(isfinite(value) for value in result):
        raise InspectionLimit("invalid_bounds")
    return result


def _bounds(obj, matrix: Matrix) -> Box:
    # The bounds already include the object's own matrix. Only outer form transforms remain.
    values = [c_float() for _ in range(4)]
    if not raw.FPDFPageObj_GetBounds(obj, *values):
        raise InspectionLimit("object_bounds")
    left, bottom, right, top = (value.value for value in values)
    return _transform(((left, bottom), (left, top), (right, bottom), (right, top)), matrix)


def _clip(obj, matrix: Matrix, inherited: Box, remaining: int) -> tuple[Box, bool, int]:
    clip = raw.FPDFPageObj_GetClipPath(obj)
    if not clip:
        return inherited, True, remaining
    rectangular = True
    for index in range(max(0, raw.FPDFClipPath_CountPaths(clip))):
        count = raw.FPDFClipPath_CountPathSegments(clip, index)
        remaining -= count
        if count <= 0 or remaining < 0:
            raise InspectionLimit("clip_limit")
        points = []
        moves = 0
        has_curve = False
        x, y = c_float(), c_float()
        for offset in range(count):
            segment = raw.FPDFClipPath_GetPathSegment(clip, index, offset)
            if not segment or not raw.FPDFPathSegment_GetPoint(segment, x, y):
                raise InspectionLimit("invalid_clip")
            points.append((x.value, y.value))
            kind = raw.FPDFPathSegment_GetType(segment)
            moves += kind == raw.FPDF_SEGMENT_MOVETO
            has_curve |= kind == raw.FPDF_SEGMENT_BEZIERTO
        bounds = _transform(points, matrix)
        inherited = overlap(inherited, bounds)
        # A general clip's bounding box does not establish glyph visibility.
        corners = set(points)
        is_rectangle = (len(corners) == 4 and len({p[0] for p in points}) == 2
                        and len({p[1] for p in points}) == 2
                        and all(x1 == x2 or y1 == y2
                                for (x1, y1), (x2, y2) in zip(points, points[1:] + points[:1])))
        a, b, c, d, _, _ = matrix
        rectangular &= (is_rectangle and moves == 1 and not has_curve
                        and ((b == c == 0) or (a == d == 0)))
    return inherited, rectangular, remaining


def visible_paint(obj, *, fill: bool, stroke: bool) -> bool:
    color = [c_uint() for _ in range(4)]
    for enabled, getter in ((fill, raw.FPDFPageObj_GetFillColor), (stroke, raw.FPDFPageObj_GetStrokeColor)):
        if enabled:
            if not getter(obj, *color):
                raise InspectionLimit("object_paint")
            if color[3].value:
                return True
    return False


def _is_drawn(path, matrix: Matrix, remaining: int) -> tuple[bool, int]:
    """Whether a path has, as seen on the page, a curve, a slanted line or a contour of more than four sides: a signature, a stamp,
    handwriting or the outline of a letter. The grounds and borders of cells are rectangles and level or upright lines."""
    fill, stroke = c_int(), c_int()
    count = raw.FPDFPath_CountSegments(path)
    remaining -= count
    if count < 0 or remaining < 0 or not raw.FPDFPath_GetDrawMode(path, fill, stroke):
        raise InspectionLimit("path_segments")
    matrix = _compose(matrix, _matrix(path))
    x, y, contours = c_float(), c_float(), []
    for index in range(count):
        segment = raw.FPDFPath_GetPathSegment(path, index)
        if not segment or not raw.FPDFPathSegment_GetPoint(segment, x, y):
            raise InspectionLimit("path_segments")
        kind = raw.FPDFPathSegment_GetType(segment)
        if kind == raw.FPDF_SEGMENT_BEZIERTO:
            return True, remaining
        if kind == raw.FPDF_SEGMENT_MOVETO or not contours:
            contours.append([])
        contours[-1].append(_transform(((x.value, y.value),), matrix)[:2])
        if raw.FPDFPathSegment_GetClose(segment) and contours[-1][0] != contours[-1][-1]:
            contours[-1].append(contours[-1][0])
    for points in contours:
        if fill.value and points[0] != points[-1]:
            points.append(points[0])
        if len(points) > 5 or any(min(abs(a - c), abs(b - d)) > .5 for (a, b), (c, d) in zip(points, points[1:])):
            return True, remaining
    return False, remaining


@dataclass
class PageObjects:
    crop: Box
    text_objects: dict[int, tuple[int, Box, bool]]
    images: list[tuple[int, Box]]
    rasters: list[Box]
    vectors: list[Box]
    evidence: bool = False
    sparse_visual: bool = False
    # Every visible painted object that is not text or an image, clipped, of any size.
    shapes: list[Box] = field(default_factory=list)
    # Of these, only when asked for: what is more than 3 pt both wide and high and is no rectangle and no level or upright line.
    drawn: list[Box] = field(default_factory=list)


def page_objects(page, *, drawn: bool = False) -> PageObjects:
    crop = page.get_bbox()
    if not all(isfinite(value) for value in crop) or area(crop) <= 0:
        raise InspectionLimit("invalid_crop")
    result = PageObjects(crop, {}, [], [], [])
    page_area = area(crop)
    order = 0
    remaining_clip, remaining_path = MAX_CLIP_SEGMENTS, MAX_PATH_SEGMENTS

    def visit(parent, matrix: Matrix, clip: Box, rectangular: bool, depth: int) -> None:
        nonlocal order, remaining_clip, remaining_path
        counter, get = ((raw.FPDFFormObj_CountObjects, raw.FPDFFormObj_GetObject)
                        if depth else (raw.FPDFPage_CountObjects, raw.FPDFPage_GetObject))
        count = counter(parent)
        if count < 0:
            raise InspectionLimit("object_count")
        if order + count > MAX_OBJECTS or depth > MAX_FORM_DEPTH:
            raise InspectionLimit("object_limit")
        for index in range(count):
            order += 1
            if order > MAX_OBJECTS:
                raise InspectionLimit("object_limit")
            obj = get(parent, index)
            if not obj:
                raise InspectionLimit("object_missing")
            kind = raw.FPDFPageObj_GetType(obj)
            clipping, simple, remaining_clip = _clip(obj, matrix, clip, remaining_clip)
            if kind == raw.FPDF_PAGEOBJ_TEXT:
                result.text_objects[cast(obj, c_void_p).value] = (order, clipping, rectangular and simple)
                continue
            if area(clipping) <= 0:
                continue
            if kind == raw.FPDF_PAGEOBJ_FORM:
                visit(obj, _compose(matrix, _matrix(obj)), clipping, rectangular and simple, depth + 1)
                continue

            bounds = overlap(_bounds(obj, matrix), clipping)
            if area(bounds) <= 0:
                continue
            left, bottom, right, top = bounds
            width, height = right - left, top - bottom
            share = area(bounds) / page_area
            curved = drawn and min(width, height) > 3 and not (rectangular and simple)      # painted through the outline of something
            if kind == raw.FPDF_PAGEOBJ_IMAGE:
                result.images.append((order, bounds))
                result.evidence = True
                if min(width, height) >= 24 and share >= .01:
                    result.rasters.append(bounds)
                result.sparse_visual |= min(width, height) >= 12
            elif kind == raw.FPDF_PAGEOBJ_PATH:
                fill, stroke = c_int(), c_int()
                if not raw.FPDFPath_GetDrawMode(obj, fill, stroke):
                    raise InspectionLimit("path_paint")
                if not visible_paint(obj, fill=bool(fill.value), stroke=bool(stroke.value)):
                    continue
                result.evidence = True
                result.shapes.append(bounds)
                if drawn and not curved and min(width, height) > 3:
                    curved, remaining_path = _is_drawn(obj, matrix, remaining_path)
                if height > 3 and width < 10 * height and min(width, height) >= 12:
                    result.sparse_visual = True
                    if share >= .001:
                        result.vectors.append(bounds)
            else:
                result.evidence = True
                result.shapes.append(bounds)
            if curved and kind != raw.FPDF_PAGEOBJ_IMAGE:
                result.drawn.append(bounds)

    visit(page, _IDENTITY, crop, True, 0)
    return result


def union_area(boxes: list[Box]) -> float:
    """Sweep rectangle edges, maintaining union length on compressed vertical spans."""
    if not boxes:
        return 0.0
    ys = sorted({y for _, bottom, _, top in boxes for y in (bottom, top)})
    index = {y: offset for offset, y in enumerate(ys)}
    events = sorted((x, index[bottom], index[top], change)
                    for left, bottom, right, top in boxes for x, change in ((left, 1), (right, -1)))
    counts = [0] * (4 * len(ys))
    lengths = [0.0] * len(counts)

    def update(node, start, end, bottom, top, change):
        if bottom <= start and end <= top:
            counts[node] += change
        else:
            middle = (start + end) // 2
            if bottom < middle:
                update(2 * node, start, middle, bottom, top, change)
            if top > middle:
                update(2 * node + 1, middle, end, bottom, top, change)
        if counts[node]:
            lengths[node] = ys[end] - ys[start]
        elif end - start == 1:
            lengths[node] = 0.0
        else:
            lengths[node] = lengths[2 * node] + lengths[2 * node + 1]

    total = 0.0
    previous = events[0][0]
    for x, bottom, top, change in events:
        total += (x - previous) * lengths[1]
        update(1, 0, len(ys) - 1, bottom, top, change)
        previous = x
    return total
