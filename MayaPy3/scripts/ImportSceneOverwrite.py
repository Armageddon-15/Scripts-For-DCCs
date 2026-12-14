# -*- coding: utf-8 -*-
"""Import model copies and replace other same-named nodes in a Maya scene."""

from __future__ import unicode_literals

import os
from collections import Counter, defaultdict
from uuid import uuid4

from maya import cmds
from maya.api import OpenMaya as om


_SCENE_SCRIPT_TYPES = {"uiConfigurationScriptNode": 3, "sceneConfigurationScriptNode": 6}
_MODEL_SHAPES = ("mesh", "nurbsSurface", "subdiv")


def _leaf(path):
    return path.rsplit("|", 1)[-1]


def _destination(path):
    return "|".join(part.rsplit(":", 1)[-1] for part in path.split("|"))


def _is_scene_script(node, name):
    script_type = _SCENE_SCRIPT_TYPES.get(name)
    return (script_type is not None and cmds.nodeType(node) == "script"
            and cmds.getAttr(node + ".scriptType") == script_type)


def _model_branches(shapes):
    """A model and all its children travel together, including intermediate shapes."""
    models = {shape.rsplit("|", 1)[0] for shape in shapes}
    branches = cmds.ls(list(models), dag=True, long=True, allPaths=True) if models else []
    return models, set(branches or [])


def _matches(original, transforms, incoming):
    """Compare namespace-free paths first, then unique transform names."""
    if not incoming:
        return {}
    by_path = defaultdict(list)
    by_name = defaultdict(list)
    for path in original:
        if path in transforms or not path.startswith("|"):
            target = _destination(path)
            by_path[target].append(path)
            if path in transforms:
                by_name[_leaf(target)].append(path)

    targets = {}
    for source in incoming:
        target = _destination(source)
        if target in targets:
            raise RuntimeError("源场景中多个节点去掉命名空间后同名：{}".format(target))
        targets[target] = source

    new_transforms = set(cmds.ls(incoming, type="transform", long=True) or [])
    counts = Counter(_leaf(_destination(path)) for path in new_transforms)
    matches = {}
    for target, source in targets.items():
        if source.startswith("|") and source not in new_transforms:
            continue  # Shapes are replaced with their owner.
        candidates = by_path[target]
        if _is_scene_script(source, target):
            # Playback and UI configuration belong to the top-level scene.
            candidates = [target] if target in original else []
        if len(candidates) > 1:
            raise RuntimeError("当前场景中多个节点匹配 {}：{}".format(
                target, "、".join(sorted(candidates))))
        if candidates:
            matches[candidates[0]] = source
        elif source in new_transforms:
            name = _leaf(target)
            if counts[name] == 1 and len(by_name[name]) == 1:
                matches[by_name[name][0]] = source
    return matches


def _plan_children(matches):
    removed = set(matches)
    moves = []
    for old, new in matches.items():
        if not old.startswith("|"):
            continue
        for child in cmds.listRelatives(old, children=True, fullPath=True) or []:
            if cmds.objectType(child, isAType="transform"):
                if child not in matches:
                    moves.append((child, new))
            else:
                removed.add(child)
    return removed, moves


def _check_editable(nodes):
    protected = set(cmds.ls(defaultNodes=True, long=True) or [])
    protected.update(cmds.ls(persistentNodes=True, long=True) or [])
    protected.update(cmds.ls(lockedNodes=True, long=True) or [])
    protected.update(cmds.ls(referencedNodes=True, long=True) or [])
    for camera in cmds.ls(type="camera", long=True) or []:
        if cmds.camera(camera, query=True, startupCamera=True):
            protected.update([camera, camera.rsplit("|", 1)[0]])
    for node in sorted(nodes):
        if node in protected:
            raise RuntimeError("无法覆盖或移动受保护的节点：{}".format(node))
        if node.startswith("|"):
            path = om.MSelectionList().add(node).getDagPath(0)
            if path.isInstanced():
                raise RuntimeError("覆盖会影响其他实例，请先解除实例关系：{}".format(node))


def _outgoing_connections(node):
    """Read the actual destination node so duplicate DAG names stay unambiguous."""
    obj = om.MSelectionList().add(node).getDependNode(0)
    for source in om.MFnDependencyNode(obj).getConnections():
        for dest in source.connectedTo(False, True):
            consumer = dest.node()
            if consumer.hasFn(om.MFn.kDagNode):
                path = om.MFnDagNode(consumer).fullPathName()
            else:
                path = om.MFnDependencyNode(consumer).name()
            yield source.name().split(".", 1)[1], path, dest.name().split(".", 1)[1]


def _keep_bindings(matches, removed, original):
    """Preserve shading memberships and DG outputs consumed by surviving nodes."""
    consumers = original.difference(removed, cmds.ls(defaultNodes=True, long=True) or [])
    for old, new in matches.items():
        if old.startswith("|"):
            continue
        if cmds.nodeType(old) == cmds.nodeType(new) == "shadingEngine":
            members = cmds.sets(old, query=True) or []
            if members:
                keep = [m for m in cmds.ls(members, long=True) or []
                        if m.split(".", 1)[0] not in removed]
                if keep:
                    cmds.sets(keep, edit=True, forceElement=new)

        # Snapshot the plugs before reconnecting them changes the graph.
        for attr, consumer, input_attr in list(_outgoing_connections(old)):
            output = new + "." + attr
            if consumer in consumers and cmds.objExists(output):
                cmds.connectAttr(output, consumer + "." + input_attr, force=True)


def _apply(matches, moves, incoming, stage, models, history_copies):
    # Moving a local-only branch can change the path of a matched grandchild.
    # Keep its Maya object until all branches are in their final locations.
    dag_roots = []
    dg_nodes = []
    for old in matches:
        if not old.startswith("|"):
            dg_nodes.append(old)
        elif old.rpartition("|")[0] not in matches:
            node = om.MSelectionList().add(old).getDependNode(0)
            dag_roots.append(om.MFnDagNode(node))
    # Move the deepest children first while their original paths still resolve.
    for child, new_parent in sorted(moves, key=lambda item: -item[0].count("|")):
        if cmds.ls(child, dag=True, type=_MODEL_SHAPES):
            cmds.parent(child, new_parent, absolute=True)
        else:
            cmds.parent(child, new_parent, relative=True)
    roots = dg_nodes + [node.fullPathName() for node in dag_roots]
    if roots:
        cmds.delete(roots)

    namespaces = cmds.namespaceInfo(stage, listOnlyNamespaces=True, recurse=True,
                                    absoluteName=True) or []
    locked = set(cmds.ls(incoming, lockedNodes=True, long=True) or []) if incoming else set()
    # Give normal nodes their exact names first. Resolve the mesh parents again
    # afterwards because renaming a group changes its children's full DAG paths.
    model_nodes = {path: om.MFnDagNode(om.MSelectionList().add(path).getDependNode(0))
                   for path in models.intersection(incoming)}
    copies = models | history_copies
    for path in sorted(incoming, key=lambda p: (p in copies, -p.count("|"), p)):
        is_copy = path in copies
        was_locked = path in locked
        target = _destination(_leaf(path))
        if is_copy:
            target += "_New"
        if path in model_nodes:
            path = model_nodes[path].fullPathName()
        if was_locked:
            cmds.lockNode(path, lock=False)
        renamed = cmds.rename(path, ":" + target, ignoreShape=True)
        if was_locked:
            cmds.lockNode(renamed, lock=True)
        if not is_copy and _leaf(renamed) != target:
            raise RuntimeError("名称冲突，无法导入为：{}".format(target))
    for ns in sorted(namespaces, key=lambda name: -name.count(":")):
        cmds.namespace(removeNamespace=ns)
    cmds.namespace(removeNamespace=stage)


def _merge_layer_managers(stage):
    """Maya owns one root display/render layer manager and default layer."""
    for manager, default, layer_type, array in (
            ("renderLayerManager", "defaultRenderLayer", "renderLayer", "renderLayerId"),
            ("layerManager", "defaultLayer", "displayLayer", "displayLayerId")):
        staged_manager = stage + ":" + manager
        staged_default = stage + ":" + default
        manager_type = layer_type + "Manager"
        if (cmds.objExists(staged_manager) and cmds.objExists(manager)
                and cmds.nodeType(staged_manager) == cmds.nodeType(manager) == manager_type):
            layers = cmds.listConnections(staged_manager, source=True, destination=False,
                                          type=layer_type, plugs=True) or []
            indices = cmds.getAttr(manager + "." + array, multiIndices=True) or []
            index = max(indices) + 1 if indices else 0
            for plug in layers:
                if plug.split(".", 1)[0] != staged_default.lstrip(":"):
                    cmds.connectAttr(plug, "{}.{}[{}]".format(manager, array, index))
                    index += 1
            cmds.delete(staged_manager)
        if (cmds.objExists(staged_default) and cmds.objExists(default)
                and cmds.nodeType(staged_default) == cmds.nodeType(default) == layer_type):
            cmds.delete(staged_default)


def _merge_scene_defaults(stage):
    _merge_layer_managers(stage)
    for ns in cmds.namespaceInfo(stage, listOnlyNamespaces=True, recurse=True,
                                 absoluteName=True) or []:
        _merge_layer_managers(ns)
        # Flattened references can each contribute a copy of Maya's scene metadata.
        for name in _SCENE_SCRIPT_TYPES:
            node = ns + ":" + name
            if cmds.objExists(node) and _is_scene_script(node, name):
                cmds.delete(node)
        for name in ("shapeEditorManager", "poseInterpolatorManager"):
            node = ns + ":" + name
            if (cmds.objExists(node) and cmds.nodeType(node) == name
                    and cmds.objExists(":" + name) and cmds.nodeType(":" + name) == name
                    and not cmds.listConnections(node)):
                cmds.delete(node)


def _read_scene(file_path, stage):
    errors = []
    warnings = []

    def collect(message, kind, _client_data):
        if kind == om.MCommandMessage.kError:
            errors.append(message.strip())
        elif kind == om.MCommandMessage.kWarning:
            warnings.append(message.strip())

    cmds.file(resetError=True)
    callback = om.MCommandMessage.addCommandOutputCallback(collect)
    try:
        cmds.file(file_path, i=True, namespace=stage, ignoreVersion=True,
                  preserveReferences=False, loadReferenceDepth="all", executeScriptNodes=False)
        read_error = cmds.file(query=True, errorStatus=True)
    finally:
        om.MMessage.removeCallback(callback)

    if read_error and not errors:
        # Maya also sets its read-error flag for preserved editor layout nodes.
        # Only accept it when every specific warning has a known explanation.
        specific = [w for w in warnings if not w.startswith((
            "Errors have occurred while reading this scene", "Frame rate mismatch:"))]
        known = (
            "Unrecognized node type 'nodeGraphEditorInfo'; preserving node information during this session.",
            "':defaultArnoldDisplayDriver.message' is already connected to ':defaultArnoldRenderOptions.drivers'.",
        )
        errors = [w for w in specific if not w.endswith(known)]
        if not specific:
            errors = warnings or ["Maya 报告文件读取不完整，详情见 Script Editor。"]
    if errors:
        raise RuntimeError("Maya 读取场景时出错：{}\n{}".format(file_path, errors[0]))


def import_scene(file_path):
    """Import an .ma or .mb into the current scene and return the replacement count.

    Imported model transforms get a _New suffix. Existing models keep their
    construction history. Imported names and match paths omit namespaces.
    When replacing a group, retained model branches keep their world placement.
    Other local children keep their local transforms. Source references are
    imported as local nodes. Maya file imports affect undo history.
    """
    file_path = os.path.abspath(file_path)
    if not os.path.isfile(file_path) or not file_path.lower().endswith((".ma", ".mb")):
        raise ValueError("请选择存在的 Maya 场景文件（.ma 或 .mb）：{}".format(file_path))

    stage = ":overwriteImport_" + uuid4().hex
    relative = cmds.namespace(query=True, relativeNames=True)
    undo_enabled = cmds.undoInfo(query=True, state=True)
    rollback = False
    try:
        if relative:
            cmds.namespace(relativeNames=False)
        original = set(cmds.ls(long=True) or [])
        transforms = set(cmds.ls(type="transform", long=True) or [])
        old_shapes = cmds.ls(dag=True, type=_MODEL_SHAPES, long=True, allPaths=True) or []
        _, old_branches = _model_branches(old_shapes)
        history = cmds.listHistory(old_shapes, pruneDagObjects=True) if old_shapes else []
        old_history = {_destination(n) for n in history or []
                       if n in original and not n.startswith("|")}
        _read_scene(file_path, stage)
        pattern = stage + "::*"
        # Maya can leave locked reference-node shells after flattening references.
        shells = cmds.ls(pattern, type="reference") or []
        if shells:
            cmds.lockNode(shells, lock=False)
            cmds.delete(shells)

        # Import resets Maya's undo queue. Start the edit chunk afterwards so
        # rollback restores the old scene before the staged import is discarded.
        if not undo_enabled:
            cmds.undoInfo(stateWithoutFlush=True)
        cmds.undoInfo(openChunk=True, chunkName="Import Scene Overwrite")
        try:
            marker = cmds.createNode("network", name=stage + ":rollback#", skipSelect=True)
            rollback = True
            cmds.delete(marker)
            _merge_scene_defaults(stage)
            incoming = cmds.ls(pattern, long=True) or []
            shapes = cmds.ls(pattern, type=_MODEL_SHAPES, long=True, allPaths=True) or []
            models, branches = _model_branches(shapes)
            history_copies = {n for n in incoming
                              if not n.startswith("|") and _destination(n) in old_history}
            replaceable = [n for n in incoming if n not in branches and n not in history_copies]
            matches = _matches(original - old_branches, transforms, replaceable)
            removed, moves = _plan_children(matches)
            _check_editable(removed.union(child for child, _ in moves))
            _keep_bindings(matches, removed, original)
            _apply(matches, moves, incoming, stage, models, history_copies)
        finally:
            cmds.undoInfo(closeChunk=True)
    except Exception:
        if rollback:
            cmds.undo()
        if cmds.namespace(exists=stage):
            locked = cmds.ls(stage + "::*", lockedNodes=True, long=True) or []
            if locked:
                cmds.lockNode(locked, lock=False)
            cmds.namespace(removeNamespace=stage, deleteNamespaceContent=True)
        raise
    finally:
        if not undo_enabled:
            cmds.undoInfo(stateWithoutFlush=False)
        if relative:
            cmds.namespace(relativeNames=True)

    om.MGlobal.displayInfo("导入完成，新增 {} 个模型，覆盖 {} 个同名节点。".format(
        len(models.intersection(incoming)), len(matches)))
    return len(matches)


def main():
    paths = cmds.fileDialog2(fileMode=1, caption="导入 Maya 场景（模型加 _New，其他同名节点覆盖）",
                             fileFilter="Maya 场景 (*.ma *.mb)")
    if paths:
        return import_scene(paths[0])


if __name__ == "__main__":
    main()
