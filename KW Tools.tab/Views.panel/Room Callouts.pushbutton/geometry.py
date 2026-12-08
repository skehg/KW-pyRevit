import math

from pyrevit import DB


class _BoundaryPoints(list):
    """Keep the application's short-curve tolerance with the room outline."""

    def __init__(self, points, short_curve_tolerance):
        super().__init__(points)
        self.short_curve_tolerance = short_curve_tolerance


class _PlanPoint:
    __slots__ = ("X", "Y")

    def __init__(self, point):
        self.X, self.Y = point.X, point.Y


def _plan_points(points):
    # Avoid repeated pythonnet property calls inside the quadratic checks.
    return [_PlanPoint(point) for point in points]


def _area(points):
    if not points:
        return 0.0
    origin = points[0]
    return 0.5 * sum(
        (p.X - origin.X) * (q.Y - origin.Y)
        - (q.X - origin.X) * (p.Y - origin.Y)
        for p, q in zip(points, points[1:] + points[:1])
    )


def _inside(point, polygon):
    inside = False
    for a, b in zip(polygon, polygon[1:] + polygon[:1]):
        if (a.Y > point.Y) != (b.Y > point.Y):
            crossing = a.X + (point.Y - a.Y) * (b.X - a.X) / (b.Y - a.Y)
            if point.X < crossing:
                inside = not inside
    return inside


def _points(segments, short_curve_tolerance):
    points = []
    curved = False
    for segment in segments:
        curve = segment.GetCurve()
        curved = curved or not isinstance(curve, DB.Line)
        vertices = list(curve.Tessellate())
        for point in vertices[:-1]:
            if not points or point.DistanceTo(points[-1]) > 1e-8:
                points.append(point)
    if len(points) < 3:
        raise ValueError("The room boundary has fewer than three vertices.")
    for a, b in zip(points, points[1:] + points[:1]):
        if a.DistanceTo(b) <= short_curve_tolerance:
            raise ValueError(
                "The room boundary has segments shorter than Revit's tolerance."
            )
    return points, curved


def room_outline(room, short_curve_tolerance):
    options = DB.SpatialElementBoundaryOptions()
    try:
        boundaries = room.GetBoundarySegments(options)
        if not boundaries:
            raise ValueError("The room is unplaced, unenclosed, or has no boundary.")
        loops = [_points(loop, short_curve_tolerance) for loop in boundaries]
    finally:
        options.Dispose()
    outer, curved = max(loops, key=lambda item: abs(_area(item[0])))
    if abs(_area(outer)) < short_curve_tolerance ** 2:
        raise ValueError("The room boundary has no usable area.")
    for points, inner_curved in loops:
        if points is outer:
            continue
        if not all(_inside(point, outer) for point in points):
            raise ValueError("The room has disconnected outer boundary regions.")
        curved = curved or inner_curved
    return _BoundaryPoints(outer, short_curve_tolerance), curved


def _cross(a, b, c):
    return (b.X - a.X) * (c.Y - a.Y) - (b.Y - a.Y) * (c.X - a.X)


def _point_segment_distance(p, a, b):
    dx, dy = b.X - a.X, b.Y - a.Y
    length2 = dx * dx + dy * dy
    if not length2:
        return math.hypot(p.X - a.X, p.Y - a.Y)
    t = max(0.0, min(1.0, ((p.X - a.X) * dx + (p.Y - a.Y) * dy) / length2))
    return math.hypot(p.X - (a.X + t * dx), p.Y - (a.Y + t * dy))


def _segments_intersect(a, b, c, d, epsilon):
    # Distances as well as orientation handle collinear touches and overlaps.
    ab_c, ab_d = _cross(a, b, c), _cross(a, b, d)
    cd_a, cd_b = _cross(c, d, a), _cross(c, d, b)
    if ((ab_c > 0 > ab_d or ab_d > 0 > ab_c)
            and (cd_a > 0 > cd_b or cd_b > 0 > cd_a)):
        return True
    return min(
        _point_segment_distance(a, c, d), _point_segment_distance(b, c, d),
        _point_segment_distance(c, a, b), _point_segment_distance(d, a, b)
    ) <= epsilon


def _simple(points, tolerance):
    points = _plan_points(points)
    count = len(points)
    if count < 3 or abs(_area(points)) <= tolerance * tolerance:
        return False
    for i in range(count):
        a, b = points[i], points[(i + 1) % count]
        if math.hypot(a.X - b.X, a.Y - b.Y) <= tolerance:
            return False
        c = points[(i + 2) % count]
        if abs(_cross(a, b, c)) <= 1e-10 and (
                (a.X - b.X) * (c.X - b.X) + (a.Y - b.Y) * (c.Y - b.Y) > 0):
            return False
        for j in range(i + 1, count):
            if j == i + 1 or (i == 0 and j == count - 1):
                continue
            if _segments_intersect(a, b, points[j], points[(j + 1) % count], 1e-8):
                return False
    return True


def _valid_offset(outline, source, offset, tolerance):
    """Check simplicity, enclosure and minimum distance to every source edge."""
    outline, source = _plan_points(outline), _plan_points(source)
    if not _simple(outline, tolerance) or not _inside(source[0], outline):
        return False
    # Account for WPF's flattening and floating point arithmetic, not a
    # reduced offset. This is below 0.004 mm in Revit's internal feet.
    epsilon = max(1e-7, abs(offset) * 1e-7)
    required = max(0.0, offset - epsilon)
    for a, b in zip(outline, outline[1:] + outline[:1]):
        for c, d in zip(source, source[1:] + source[:1]):
            if _segments_intersect(a, b, c, d, 1e-9):
                return False
            if min(_point_segment_distance(a, c, d),
                   _point_segment_distance(b, c, d),
                   _point_segment_distance(c, a, b),
                   _point_segment_distance(d, a, b)) < required:
                return False
    return True


def _expanded_outline(points, offset):
    """Union the footprint with its miter-joined stroke in memory.

    WPF is part of the Windows/.NET host; no model objects are modified.
    Local coordinates avoid losing precision in models far from the origin.
    """
    import clr
    clr.AddReference("PresentationCore")
    clr.AddReference("WindowsBase")
    from System.Windows import Point
    from System.Windows.Media import (
        Geometry, GeometryCombineMode, LineSegment, PathFigure, PathGeometry,
        Pen, PenLineJoin, ToleranceType,
    )

    origin = points[0]
    figure = PathFigure()
    figure.StartPoint = Point(0, 0)
    figure.IsClosed = True
    figure.IsFilled = True
    for point in points[1:]:
        figure.Segments.Add(LineSegment(
            Point(point.X - origin.X, point.Y - origin.Y), True
        ))
    path = PathGeometry()
    path.Figures.Add(figure)
    pen = Pen()
    # WPF's internal polygon quantization can cut a fraction of a millimetre
    # inside the mathematical stroke. Bias outward by 0.003048 mm and verify
    # the actual clearance below; never compensate by reducing the offset.
    pen.Thickness = (offset + 1e-5) * 2
    pen.LineJoin = PenLineJoin.Miter
    pen.MiterLimit = 100
    precision = 1e-7
    stroke = path.GetWidenedPathGeometry(pen, precision, ToleranceType.Absolute)
    union = Geometry.Combine(
        path, stroke, GeometryCombineMode.Union, None,
        precision, ToleranceType.Absolute,
    ).GetFlattenedPathGeometry(precision, ToleranceType.Absolute)
    outlines = []
    for figure in union.Figures:
        vertices = [figure.StartPoint]
        for segment in figure.Segments:
            if hasattr(segment, "Points"):
                vertices.extend(segment.Points)
            elif hasattr(segment, "Point"):
                vertices.append(segment.Point)
            else:
                raise ValueError("The footprint offset contains an unsupported curve.")
        outline = [DB.XYZ(origin.X + p.X, origin.Y + p.Y, origin.Z) for p in vertices]
        if len(outline) > 1 and outline[0].DistanceTo(outline[-1]) <= 1e-8:
            outline.pop()
        if len(outline) >= 3:
            outlines.append(outline)
    if not outlines:
        raise ValueError("The footprint offset produced no boundary.")
    outer = max(outlines, key=lambda item: abs(_area(item)))
    if any(not _inside(other[0], outer) for other in outlines if other is not outer):
        raise ValueError("The footprint offset produced disconnected regions.")
    return outer


def _make_loop(points):
    loop = DB.CurveLoop()
    for a, b in zip(points, points[1:] + points[:1]):
        loop.Append(DB.Line.CreateBound(a, b))
    if not loop.IsCounterclockwise(DB.XYZ.BasisZ):
        loop.Flip()
    return loop


def footprint_loop(points, offset):
    if not math.isfinite(offset) or offset < 0:
        raise ValueError("The footprint offset must be finite and non-negative.")
    tolerance = getattr(points, "short_curve_tolerance", 1e-8)
    if not _simple(points, tolerance):
        raise ValueError("The room footprint is not a simple usable boundary.")
    loop = _make_loop(points)
    if not offset:
        return loop

    # Preserve Revit's existing mitered result when it is geometrically valid.
    # CreateViaOffset may either throw or return a self-intersecting loop.
    from Autodesk.Revit.Exceptions import ArgumentException, InternalException, InvalidOperationException
    try:
        candidate = DB.CurveLoop.CreateViaOffset(loop, offset, DB.XYZ.BasisZ)
    except (ArgumentException, InternalException, InvalidOperationException):
        candidate = None
    if candidate is not None and _valid_offset(
            loop_points(candidate), points, offset, tolerance):
        return candidate

    outline = _expanded_outline(points, offset)
    if not _valid_offset(outline, points, offset, tolerance):
        raise ValueError(
            "Cannot construct a valid footprint at the requested offset; "
            "the expanded boundary is invalid or below Revit's curve tolerance."
        )
    return _make_loop(outline)


def view_corners(points, view, offset):
    origin = points[0]
    right, up = view.RightDirection, view.UpDirection
    xs = [(point - origin).DotProduct(right) for point in points]
    ys = [(point - origin).DotProduct(up) for point in points]
    return (
        origin + right * (min(xs) - offset) + up * (min(ys) - offset),
        origin + right * (max(xs) + offset) + up * (max(ys) + offset),
    )


def loop_points(loop):
    return [curve.GetEndPoint(0) for curve in loop]
