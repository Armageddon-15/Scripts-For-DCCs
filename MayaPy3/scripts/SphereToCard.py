"""Create one original-size +Y-facing bbox card per selected Maya mesh.

The card is not shrunk. UV channel 1 (the second UV set) stores, in U only,
the distance from the card center to each vertex along its radial normal.
Distances are converted from Maya's current linear unit to UE centimeters.
"""

from __future__ import annotations

import math
import re

import maya.api.OpenMaya as om
import maya.cmds as cmds


DEFAULT_TEXTURE_UV_SET = "map1"       # UE UV0
DEFAULT_DATA_UV_SET = "uv1"           # UE UV1
DEFAULT_UE_SCALE_MULTIPLIER = 1.0


_MAYA_UNIT_TO_CENTIMETERS = {
    "mm": 0.1,
    "cm": 1.0,
    "m": 100.0,
    "km": 100000.0,
    "in": 2.54,
    "ft": 30.48,
    "yd": 91.44,
    "mi": 160934.4,
}


def _mayaUnitToCentimeters():
    """Return (centimeters per Maya unit, current Maya unit name)."""
    unit = cmds.currentUnit(query=True, linear=True)
    try:
        return _MAYA_UNIT_TO_CENTIMETERS[unit], unit
    except KeyError:
        raise ValueError("Unsupported Maya linear unit: {}".format(unit))


def _safeName(dag_path):
    short_name = dag_path.rsplit("|", 1)[-1].rsplit(":", 1)[-1]
    return re.sub(r"[^A-Za-z0-9_]", "_", short_name)


def _selectedMeshTransforms():
    """Return unique selected transforms containing polygon mesh shapes."""
    selected = cmds.ls(selection=True, long=True, objectsOnly=True) or []
    transforms = []

    for node in selected:
        node_type = cmds.nodeType(node)
        if node_type == "mesh":
            parents = cmds.listRelatives(node, parent=True, fullPath=True) or []
            node = parents[0] if parents else None
        elif node_type != "transform":
            node = None

        if not node:
            continue

        shapes = cmds.listRelatives(
            node,
            shapes=True,
            noIntermediate=True,
            fullPath=True,
            type="mesh",
        ) or []
        if shapes and node not in transforms:
            transforms.append(node)

    return transforms


def _meshFn(node):
    selection = om.MSelectionList()
    selection.add(node)
    dag_path = selection.getDagPath(0)
    if dag_path.apiType() != om.MFn.kMesh:
        dag_path.extendToShape()
    return om.MFnMesh(dag_path)


def _ensureUvSet(mesh, uv_set):
    """Create or reuse one UV set, rejecting case-insensitive duplicates."""
    uv_sets = list(mesh.getUVSetNames())
    matches = [name for name in uv_sets if name.lower() == uv_set.lower()]

    if len(matches) > 1:
        raise ValueError(
            "Duplicate UV sets match '{}': {}".format(uv_set, matches)
        )
    if matches:
        if matches[0] != uv_set:
            raise ValueError(
                "UV set '{}' conflicts with existing '{}'".format(
                    uv_set, matches[0]
                )
            )
        return

    mesh.createUVSet(uv_set)


def _writeFullCardUv(card, uv_set):
    """Write exact full-square texture coordinates into UE UV0."""
    mesh = _meshFn(card)
    _ensureUvSet(mesh, uv_set)
    mesh.clearUVs(uv_set)
    mesh.setUVs(
        [0.0, 0.0, 1.0, 1.0],
        [0.0, 1.0, 1.0, 0.0],
        uv_set,
    )
    mesh.assignUVs([4], [0, 1, 2, 3], uv_set)


def _writeNormalDistancesUv1(card, distances_cm, texture_uv_set, data_uv_set):
    """Write normal distances into UV1.U and verify UV1 uniqueness/order.

    V contains unique per-corner markers so the four UV coordinates are not
    exact duplicates. V carries no payload; shaders should read only UV1.U.
    """
    if data_uv_set.lower() == texture_uv_set.lower():
        raise ValueError("UV1 data set must not reuse the UV0 set name")
    if len(distances_cm) != 4:
        raise ValueError("A bbox card must provide exactly four UV1 values")

    mesh = _meshFn(card)
    _ensureUvSet(mesh, data_uv_set)

    uv_sets = list(mesh.getUVSetNames())
    if uv_sets.count(data_uv_set) != 1:
        raise ValueError(
            "Expected exactly one '{}' UV set, found {}".format(
                data_uv_set, uv_sets.count(data_uv_set)
            )
        )
    if uv_sets.index(data_uv_set) != 1:
        raise ValueError(
            "'{}' must be the second UV set (UE UV1); current order: {}".format(
                data_uv_set, uv_sets
            )
        )

    v_markers = [0.0, 1.0 / 3.0, 2.0 / 3.0, 1.0]
    mesh.clearUVs(data_uv_set)
    mesh.setUVs(list(distances_cm), v_markers, data_uv_set)
    mesh.assignUVs([4], [0, 1, 2, 3], data_uv_set)

    uv_pairs = list(zip(distances_cm, v_markers))
    if len(set(uv_pairs)) != 4:
        raise ValueError("UV1 contains duplicate UV coordinates: {}".format(uv_pairs))


def _writeRadialNormals(card, radial_directions):
    """Set Maya vertex-face normals to normalize(P - bboxCenter)."""
    for vertex_id, direction in enumerate(radial_directions):
        cmds.polyNormalPerVertex(
            "{}.vtx[{}]".format(card, vertex_id),
            normalXYZ=direction,
        )


def createBboxCard(source,
                   texture_uv_set=DEFAULT_TEXTURE_UV_SET,
                   data_uv_set=DEFAULT_DATA_UV_SET,
                   ue_scale_multiplier=DEFAULT_UE_SCALE_MULTIPLIER,
                   parent=None):
    """Create one unscaled +Y-facing card and write radial distance to UV1.U."""
    if ue_scale_multiplier <= 0.0:
        raise ValueError("ue_scale_multiplier must be greater than zero")

    xmin, ymin, zmin, xmax, ymax, zmax = cmds.exactWorldBoundingBox(source)
    center = (
        (xmin + xmax) * 0.5,
        (ymin + ymax) * 0.5,
        (zmin + zmax) * 0.5,
    )
    width = xmax - xmin
    depth = zmax - zmin
    if width <= 1.0e-12 or depth <= 1.0e-12:
        raise ValueError("{} has a degenerate X/Z bounding box".format(source))

    # Counter-clockwise from +Y: face normal points toward Maya +Y.
    points = [
        (xmin, center[1], zmin),
        (xmin, center[1], zmax),
        (xmax, center[1], zmax),
        (xmax, center[1], zmin),
    ]

    centimeters_per_maya_unit, _maya_unit = _mayaUnitToCentimeters()
    radial_directions = []
    distances_cm = []
    for point in points:
        offset = tuple(point[axis] - center[axis] for axis in range(3))
        distance = math.sqrt(sum(component * component for component in offset))
        if distance <= 1.0e-12:
            raise ValueError("{} contains a zero-length radial normal".format(source))

        radial_directions.append(tuple(
            component / distance for component in offset
        ))
        distances_cm.append(
            distance * centimeters_per_maya_unit * ue_scale_multiplier
        )

    created = cmds.polyCreateFacet(
        point=points,
        name="{}_bboxCard".format(_safeName(source)),
        constructionHistory=False,
    )
    card = created[0] if isinstance(created, (list, tuple)) else created

    _writeFullCardUv(card, texture_uv_set)
    _writeNormalDistancesUv1(
        card, distances_cm, texture_uv_set, data_uv_set
    )
    _writeRadialNormals(card, radial_directions)

    if parent:
        card = cmds.parent(card, parent)[0]
    return card


def buildSelectedBboxCards(
        texture_uv_set=DEFAULT_TEXTURE_UV_SET,
        data_uv_set=DEFAULT_DATA_UV_SET,
        ue_scale_multiplier=DEFAULT_UE_SCALE_MULTIPLIER,
        group_name="bbox_connectivity_cards_GRP"):
    """Create an unscaled bbox card for every selected mesh transform."""
    sources = _selectedMeshTransforms()
    if not sources:
        cmds.warning("Select at least one polygon mesh object.")
        return []

    group = group_name
    if not cmds.objExists(group):
        group = cmds.group(empty=True, name=group_name)

    cards = []
    failures = []
    cmds.undoInfo(openChunk=True, chunkName="Build BBox Connectivity Cards")
    try:
        for source in sources:
            try:
                cards.append(createBboxCard(
                    source,
                    texture_uv_set=texture_uv_set,
                    data_uv_set=data_uv_set,
                    ue_scale_multiplier=ue_scale_multiplier,
                    parent=group,
                ))
            except Exception as exc:
                failures.append("{}: {}".format(source, exc))
    finally:
        cmds.undoInfo(closeChunk=True)

    if cards:
        cmds.select(cards, replace=True)
    if failures:
        cmds.warning("Skipped objects: " + " | ".join(failures))

    print(
        "Created {} unscaled bbox card(s); UE UV1.U stores radial distance "
        "in centimeters; UV sets: '{}' then '{}'".format(
            len(cards), texture_uv_set, data_uv_set
        )
    )
    return cards


if __name__ == "__main__":
    buildSelectedBboxCards()
