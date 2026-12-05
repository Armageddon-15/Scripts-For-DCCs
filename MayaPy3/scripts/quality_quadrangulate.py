"""Quality-weighted triangle pairing with local edge-flow refinement for Maya.

Select polygon objects and run Quad Pair in ScriptLauncher, or call
quadrangulate_selected(solver_python=...). The solver needs scipy.optimize.milp
(SciPy 1.9+), either in Maya or in the specified external Python environment.
Configure an external interpreter with MAYA_QUAD_SOLVER_PYTHON or Maya's
qualityQuadrangulateSolverPython string optionVar.
"""

import json
import math
import os
import subprocess
import sys
import tempfile
import uuid
from collections import Counter, defaultdict
from functools import lru_cache
from pathlib import Path


try:
    from dcc_mcp_maya import check_maya_cancelled
except ImportError:  # Also runs without the Maya MCP adapter.
    def check_maya_cancelled():
        pass


def _refine_flow(rows, chosen, faces, points, barriers):
    """Exchange a paired triangle with its free neighbor if the surrounding strip improves."""
    blocked = {tuple(edge) for edge in barriers}
    pair_faces = {}
    quads = {}
    for edge, first, second, _ in rows:
        pair_faces[edge] = (first, second)
        left, right = set(faces[first]), set(faces[second])
        a, b = sorted(left & right)
        quads[edge] = (a, (left - right).pop(), b, (right - left).pop())
    # Negative keys represent input quads. They provide context on mixed meshes.
    fixed = {-i - 1: face for i, face in enumerate(faces) if len(face) == 4}
    quads.update(fixed)
    occupied = {}
    active_sides = defaultdict(set)
    scores = {edge: score for edge, _, _, score in rows}

    @lru_cache(maxsize=None)
    def sides(idx):
        face = quads[idx]
        return tuple(tuple(sorted((face[i - 1], vertex))) for i, vertex in enumerate(face))

    def register(idx):
        for side in sides(idx):
            active_sides[side].add(idx)
        for face in pair_faces.get(idx, ()):
            occupied[face] = idx

    @lru_cache(maxsize=300000)
    def unit(start, end):
        vector = tuple(b - a for a, b in zip(points[start], points[end]))
        length = math.sqrt(sum(x * x for x in vector))
        return tuple(x / length for x in vector) if length else (0., 0., 0.)

    def outgoing(idx, vertex, shared_neighbor):
        quad = quads[idx]
        i = quad.index(vertex)
        other = quad[i - 1] if quad[i - 1] != shared_neighbor else quad[(i + 1) % 4]
        return unit(vertex, other)

    @lru_cache(maxsize=150000)
    def alignment(idx, neighbor, side):
        # Straight continuation has opposing outward tangents at both ends
        # of the shared side. Reward each quad-to-quad link exactly once.
        value = 0.
        for vertex, other in (side, side[::-1]):
            a = outgoing(idx, vertex, other)
            b = outgoing(neighbor, vertex, other)
            cosine = -sum(x * y for x, y in zip(a, b))
            value += max(0., cosine) ** 2
        return value / 2

    def local_score(idx, removed):
        score = scores[idx]
        for side in sides(idx):
            if side in blocked:
                continue
            for neighbor in active_sides.get(side, ()):
                if neighbor != removed:
                    score += 0.5 * alignment(idx, neighbor, side)
        return score

    for idx in fixed:
        register(idx)
    for idx in chosen:
        register(idx)
    # Every accepted exchange increases shape + actual neighbor alignment,
    # preserves the quad count and keeps the original matching constraints.
    for _ in range(12):
        check_maya_cancelled()
        changed = False
        for edge, first, second, _shape_score in rows:
            a, b = occupied.get(first), occupied.get(second)
            if (a is None) == (b is None):
                continue
            old = b if a is None else a
            if local_score(edge, old) <= local_score(old, old) + 0.02:
                continue
            for side in sides(old):
                active_sides[side].remove(old)
            for face in pair_faces[old]:
                del occupied[face]
            register(edge)
            changed = True
        if not changed:
            break
    return sorted(set(occupied.values()))


def _solve(graph):
    import numpy as np
    from scipy.optimize import Bounds, LinearConstraint, milp
    from scipy.sparse import coo_matrix

    faces, rows, points, barriers = graph
    edge_ids, first, second, scores = np.asarray(rows).T
    columns = np.arange(len(rows))
    incidence = coo_matrix(
        (np.ones(2 * len(rows)), (np.r_[first, second].astype(int), np.tile(columns, 2))),
        shape=(len(faces), len(rows)),
    ).tocsc()
    solution = milp(
        -scores, integrality=np.ones(len(rows)), bounds=Bounds(0, 1),
        constraints=LinearConstraint(incidence, 0, 1),
        options={"time_limit": 100, "mip_rel_gap": 0.0005},
    )
    if solution.x is None:
        raise RuntimeError(solution.message)
    chosen = solution.x > 0.5
    if np.any(incidence @ chosen.astype(float) > 1):
        raise RuntimeError("Solver returned overlapping pairs.")
    return _refine_flow(rows, edge_ids[chosen].astype(int).tolist(), faces, points, barriers)


def _run_solver(graph, python):
    if not python:
        try:
            return _solve(graph)
        except ImportError as exc:
            raise RuntimeError("Set MAYA_QUAD_SOLVER_PYTHON to a Python with SciPy 1.9+.") from exc

    with tempfile.TemporaryDirectory(prefix="maya-quad-pair-") as temp:
        path = Path(temp) / "pairs.json"
        path.write_text(json.dumps(graph, separators=(",", ":")), encoding="utf-8")
        # Isolated mode prevents the external interpreter from importing Maya libraries.
        proc = subprocess.run(
            [python, "-I", str(Path(__file__).resolve()), "--solve", str(path)],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=180,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        if proc.returncode:
            raise RuntimeError(proc.stderr.decode(errors="replace").strip())
        return json.loads(proc.stdout)


def _mesh(shape):
    from maya.api import OpenMaya as om

    return om.MFnMesh(om.MSelectionList().add(shape).getDagPath(0))


def _faces(mesh):
    counts, vertices = mesh.getVertices()
    ids = iter(vertices)
    return [tuple(next(ids) for _ in range(n)) for n in counts]


def _materials(mesh):
    from maya.api import OpenMaya as om

    shaders, indices = mesh.getConnectedShaders(mesh.dagPath().instanceNumber())
    names = [om.MFnDependencyNode(shader).name() for shader in shaders]
    return [names[i] if i >= 0 else None for i in indices]


def _uv_sets(mesh, faces):
    sets = {}
    for name in mesh.getUVSetNames():
        counts, indices = mesh.getAssignedUVs(name)
        uv_ids = iter(indices)
        us, vs = mesh.getUVs(name)
        face_ids = [dict(zip(face, [next(uv_ids) for _ in range(n)]))
                    for face, n in zip(faces, counts)]
        sets[name] = (face_ids, list(zip(us, vs)))
    return sets


def _edge_key(iterator):
    return tuple(sorted((iterator.vertexId(0), iterator.vertexId(1))))


def _protected_edges(mesh):
    from maya import cmds
    from maya.api import OpenMaya as om

    edges = om.MItMeshEdge(mesh.dagPath())
    protected = set()
    # getCreaseEdges raises kFailure on meshes without crease data in Maya 2024.
    weights = cmds.polyCrease(mesh.dagPath().fullPathName() + ".e[*]", query=True, value=True)
    creases = {idx for idx, value in enumerate(weights or []) if value > 0}
    while not edges.isDone():
        if edges.index() % 4096 == 0:
            check_maya_cancelled()
        if edges.onBoundary() or not edges.isSmooth or edges.index() in creases:
            protected.add(_edge_key(edges))
        edges.next()
    return protected


def _score(loop, points, normal_a, normal_b):
    fold = math.degrees(normal_a.angle(normal_b))
    if fold > 50:
        return None
    sides = [points[loop[(i + 1) % 4]] - points[v] for i, v in enumerate(loop)]
    normal = normal_a + normal_b
    turns = [(sides[i - 1] ^ side) * normal for i, side in enumerate(sides)]
    if min(turns) * max(turns) <= 0:
        return None
    deviations = [abs(math.degrees((-sides[i - 1]).angle(side)) - 90)
                  for i, side in enumerate(sides)]
    worst = max(deviations)
    if worst > 60:
        return None
    lengths = [v.length() for v in sides]
    opposite = max(abs(math.log(lengths[i] / lengths[i + 2])) for i in (0, 1))
    mean = sum(deviations) / 4
    return round(1.70 - 0.84 * (worst / 60) ** 1.55 - 0.43 * (mean / 60) ** 1.4
                 - 0.39 * (fold / 50) ** 1.5 - 0.14 * min(opposite, 2), 5)


def _candidate_pairs(mesh, faces, materials, uv_sets, protected):
    from maya.api import OpenMaya as om

    points = mesh.getPoints(om.MSpace.kWorld)
    normals = [mesh.getPolygonNormal(i, om.MSpace.kWorld) for i in range(len(faces))]
    rows = []
    barriers = set(protected)
    edges = om.MItMeshEdge(mesh.dagPath())
    while not edges.isDone():
        edge_id = edges.index()
        if edge_id % 4096 == 0:
            check_maya_cancelled()
        endpoints = _edge_key(edges)
        neighbors = edges.getConnectedFaces()
        edges.next()
        if len(neighbors) != 2:
            barriers.add(endpoints)
            continue
        if endpoints in protected:
            continue
        first, second = neighbors
        if materials[first] != materials[second] or any(
                ids[first].get(v) != ids[second].get(v)
                for ids, _ in uv_sets.values() for v in endpoints):
            barriers.add(endpoints)
            continue
        left, right = faces[first], faces[second]
        if len(left) != 3 or len(right) != 3:
            continue
        tips = [set(face).difference(endpoints) for face in (left, right)]
        if any(len(tip) != 1 for tip in tips) or tips[0] == tips[1]:
            continue
        loop = (endpoints[0], tips[0].pop(), endpoints[1], tips[1].pop())
        score = _score(loop, points, normals[first], normals[second])
        if score is not None:
            rows.append((edge_id, first, second, score))
    return rows, [tuple(p)[:3] for p in points], list(barriers)


def _signatures(faces, materials, uv_sets, pairs=()):
    # Compare per-corner UV values even if Maya renumbers the UV table.
    merged = dict(pairs)
    consumed = set(merged.values())
    signatures = Counter()
    for i, face in enumerate(faces):
        if i % 4096 == 0:
            check_maya_cancelled()
        if i in consumed:
            continue
        partner = merged.get(i)
        verts = set(face) if partner is None else set(face).union(faces[partner])
        uv_signature = []
        for name, (ids, coords) in sorted(uv_sets.items()):
            mapping = ids[i].copy()
            if partner is not None:
                mapping.update(ids[partner])
            uv_signature.append((name, tuple(sorted((v, coords[k]) for v, k in mapping.items()))))
        signatures[(tuple(sorted(verts)), materials[i], tuple(uv_signature))] += 1
    return signatures


def _process(shape, python):
    from maya import cmds

    mesh = _mesh(shape)
    faces = _faces(mesh)
    triangles = sum(len(face) == 3 for face in faces)
    pairs = []
    if triangles >= 2:
        materials = _materials(mesh)
        uvs = _uv_sets(mesh, faces)
        protected = _protected_edges(mesh)
        rows, points, barriers = _candidate_pairs(mesh, faces, materials, uvs, protected)
        if rows:
            chosen = set(_run_solver((faces, rows, points, barriers), python))
            pairs = [(a, b) for idx, a, b, _ in rows if idx in chosen]
            used_faces = {face for pair in pairs for face in pair}
            if len(used_faces) != 2 * len(pairs) or len(chosen) != len(pairs):
                raise RuntimeError("Invalid triangle pairing.")
            if pairs:
                expected = _signatures(faces, materials, uvs, pairs)
                positions = [tuple(p) for p in mesh.getPoints()]
                cmds.polyDelEdge([shape + ".e[%d]" % idx for idx in sorted(chosen)],
                                 cleanVertices=False, constructionHistory=False)
                mesh = _mesh(shape)
                after = _faces(mesh)
                if ([tuple(p) for p in mesh.getPoints()] != positions
                        or _protected_edges(mesh) != protected
                        or _signatures(after, _materials(mesh), _uv_sets(mesh, after)) != expected):
                    raise RuntimeError("Mesh, UV or material verification failed for " + shape)
    return {"shape": shape, "pairs": len(pairs), "triangles": triangles - 2 * len(pairs),
            "quads": sum(len(face) == 4 for face in faces) + len(pairs)}


def quadrangulate_selected(solver_python=None):
    """Quadrangulate selected mesh objects in place, as one undoable action."""
    from maya import cmds

    selection = cmds.ls(selection=True, long=True) or []
    if not selection or any("." in node for node in selection):
        raise ValueError("Select polygon mesh objects in Object Mode.")
    shapes = []
    for node in selection:
        found = [node] if cmds.nodeType(node) == "mesh" else (
            cmds.listRelatives(node, shapes=True, noIntermediate=True, fullPath=True, type="mesh") or [])
        if not found:
            raise ValueError("Select polygon mesh objects. No mesh found on " + node)
        for shape in found:
            if _mesh(shape).dagPath().isInstanced():
                raise ValueError("Make the mesh instance unique before editing " + shape)
            if shape not in shapes:
                shapes.append(shape)
    if not cmds.undoInfo(query=True, state=True):
        raise RuntimeError("Enable Maya Undo before running Quad Pair.")
    python = solver_python or os.environ.get("MAYA_QUAD_SOLVER_PYTHON")
    if not python and cmds.optionVar(exists="qualityQuadrangulateSolverPython"):
        python = cmds.optionVar(query="qualityQuadrangulateSolverPython")
    chunk = "Quality Quadrangulate " + uuid.uuid4().hex[:8]
    cmds.waitCursor(state=True)
    try:
        cmds.undoInfo(openChunk=True, chunkName=chunk)
        try:
            reports = [_process(shape, python) for shape in shapes]
        finally:
            cmds.undoInfo(closeChunk=True)
    except BaseException:
        if cmds.undoInfo(query=True, undoName=True) == chunk:
            cmds.undo()
        raise
    finally:
        cmds.waitCursor(state=False)
    for report in reports:
        print("Quad Pair: {shape}: {pairs} new quads, {quads} total quads, "
              "{triangles} triangles remaining.".format(**report))
    cmds.inViewMessage(amg="Quad Pair: %d new quads" % sum(r["pairs"] for r in reports),
                       pos="topCenter", fade=True)
    return reports


if __name__ == "__main__":
    if sys.argv[1:2] == ["--solve"]:
        print(json.dumps(_solve(json.loads(Path(sys.argv[2]).read_text(encoding="utf-8")))))
    else:
        quadrangulate_selected()
