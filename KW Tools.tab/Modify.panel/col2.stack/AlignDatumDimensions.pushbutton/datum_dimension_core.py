# -*- coding: utf-8 -*-

DEFAULT_TOLERANCE = 1e-6


def make_signature(unique_ids):
    return tuple(sorted(unique_ids))


def components(vector):
    return vector[0], vector[1], vector[2]


def dot(left, right):
    lx, ly, lz = components(left)
    rx, ry, rz = components(right)
    return lx * rx + ly * ry + lz * rz


def subtract(left, right):
    lx, ly, lz = components(left)
    rx, ry, rz = components(right)
    return lx - rx, ly - ry, lz - rz


def length_squared(vector):
    return dot(vector, vector)


def is_negligible(vector, tolerance=DEFAULT_TOLERANCE):
    return length_squared(vector) <= tolerance * tolerance


def are_same_direction(left, right, tolerance=DEFAULT_TOLERANCE):
    left_length_squared = length_squared(left)
    right_length_squared = length_squared(right)
    if left_length_squared <= tolerance * tolerance:
        return False
    if right_length_squared <= tolerance * tolerance:
        return False
    cosine = dot(left, right) / ((left_length_squared * right_length_squared) ** 0.5)
    return cosine >= 1.0 - tolerance


def are_parallel(left, right, tolerance=DEFAULT_TOLERANCE):
    left_length_squared = length_squared(left)
    right_length_squared = length_squared(right)
    if left_length_squared <= tolerance * tolerance:
        return False
    if right_length_squared <= tolerance * tolerance:
        return False
    cosine = dot(left, right) / ((left_length_squared * right_length_squared) ** 0.5)
    return abs(cosine) >= 1.0 - tolerance


def orientations_match(source_normal, target_normal, source_up, target_up,
                       tolerance=DEFAULT_TOLERANCE):
    return (
        are_same_direction(source_normal, target_normal, tolerance)
        and are_same_direction(source_up, target_up, tolerance)
    )


def view_plane_translation(source_origin, target_origin, target_view_normal,
                           tolerance=DEFAULT_TOLERANCE):
    delta = subtract(source_origin, target_origin)
    normal_length_squared = length_squared(target_view_normal)
    if normal_length_squared <= tolerance * tolerance:
        raise ValueError("The target view direction is invalid.")
    normal_scale = dot(delta, target_view_normal) / normal_length_squared
    normal_component = (
        target_view_normal[0] * normal_scale,
        target_view_normal[1] * normal_scale,
        target_view_normal[2] * normal_scale,
    )
    return subtract(delta, normal_component)


def dimension_line_translation(source_origin, target_origin,
                               target_view_normal, dimension_direction,
                               tolerance=DEFAULT_TOLERANCE):
    translation = view_plane_translation(
        source_origin,
        target_origin,
        target_view_normal,
        tolerance,
    )
    direction_length_squared = length_squared(dimension_direction)
    if direction_length_squared <= tolerance * tolerance:
        raise ValueError("The dimension direction is invalid.")
    direction_scale = (
        dot(translation, dimension_direction) / direction_length_squared
    )
    direction_component = (
        dimension_direction[0] * direction_scale,
        dimension_direction[1] * direction_scale,
        dimension_direction[2] * direction_scale,
    )
    return subtract(translation, direction_component)
