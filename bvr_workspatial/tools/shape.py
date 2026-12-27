"""Bounded local edits. No Blender imports or writes."""
from math import dist, isfinite
from ..coordinates import finite_vector

MAX_VERTS = 10_000
MAX_POINTS = 512


def extrusion_count(vertices, corners, distance):
    if vertices < 3 or corners < 3 or vertices + corners > MAX_VERTS:
        raise ValueError("Extrusion exceeds prepared mesh budget")
    if not isfinite(distance) or not 0 < abs(distance) <= 2:
        raise ValueError("Use a nonzero local distance up to 2")
    return vertices + corners


def displacement(vertices, center, normal, radius, strength):
    """One compact, smooth displacement dab, in mesh coordinates."""
    center, normal = finite_vector(center), finite_vector(normal)
    if not 0 < radius <= 5 or not 0 < abs(strength) <= 1 or len(vertices) > MAX_VERTS:
        raise ValueError("Invalid brush or mesh budget")
    changes = []
    for i, v in enumerate(vertices):
        v = finite_vector(v)
        t = dist(v, center) / radius
        if t >= 1:
            continue
        scale = strength * (1 - t*t)**2
        changes.append((i, tuple(x + n*scale for x, n in zip(v, normal))))
        if len(changes) > 2048:
            raise ValueError("Reduce radius below 2049 affected vertices")
    if not changes:
        raise ValueError("Brush missed vertices. Aim closer or increase radius")
    return tuple(changes)


def append_point(points, point, threshold):
    p = finite_vector(point)
    if len(points) >= MAX_POINTS:
        return False
    if not points or dist(p, points[-1]) >= threshold:
        points.append(p)
    return True
