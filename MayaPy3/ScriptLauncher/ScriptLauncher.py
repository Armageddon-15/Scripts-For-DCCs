# -*- coding: utf-8 -*-
"""A JSON-driven launcher for registered Maya Python scripts.

Run this file in Maya directly, or open it from the shelf button created by
``InstallScriptLauncher.py``.

Double-clicking an item executes that file with ``__name__ == "__main__"``.
Scripts are registered in the sibling ``ScriptLauncher.json`` file.
"""

from __future__ import absolute_import, print_function

import io
import json
import os
import sys
import traceback
from collections import OrderedDict

import maya.cmds as cmds


WINDOW_NAME = "mayaPy3ScriptLauncher"
WINDOW_TITLE = u"MayaPy3 脚本启动器"

_ROOT_DIR = os.path.dirname(os.path.abspath(__file__))
_MAYAPY3_DIR = os.path.dirname(_ROOT_DIR)
_REGISTRY_PATH = os.path.join(_ROOT_DIR, "ScriptLauncher.json")
_TEXT_TYPE = type(u"")
_SCRIPT_ENTRIES = OrderedDict()
_CONTROLS = {}


def _mayaMessage(message, error=False):
    """Write a message both to Maya and to the launcher's status line."""
    message = _TEXT_TYPE(message)
    status = _CONTROLS.get("status")
    if status and cmds.control(status, exists=True):
        cmds.text(status, edit=True, label=message)

    try:
        import maya.api.OpenMaya as om
        if error:
            om.MGlobal.displayError(message)
        else:
            om.MGlobal.displayInfo(message)
    except Exception:
        print(message)


def _loadRegistry():
    """Load and validate script entries from ``ScriptLauncher.json``."""
    with io.open(_REGISTRY_PATH, "r", encoding="utf-8") as registry_file:
        registry = json.load(registry_file)

    raw_entries = registry.get("scripts")
    if not isinstance(raw_entries, list):
        raise ValueError(u"JSON 顶层必须包含 scripts 数组")

    entries = []
    for index, raw_entry in enumerate(raw_entries, 1):
        if not isinstance(raw_entry, dict):
            raise ValueError(u"第 {} 项必须是对象".format(index))

        relative_path = raw_entry.get("path")
        name = raw_entry.get("name")
        description = raw_entry.get("description", u"")
        if not isinstance(relative_path, _TEXT_TYPE) or not relative_path.strip():
            raise ValueError(u"第 {} 项缺少有效的 path".format(index))
        if not isinstance(name, _TEXT_TYPE) or not name.strip():
            raise ValueError(u"第 {} 项缺少有效的 name".format(index))
        if not isinstance(description, _TEXT_TYPE):
            raise ValueError(u"第 {} 项的 description 必须是字符串".format(index))

        relative_path = relative_path.strip().replace("/", os.sep)
        full_path = os.path.abspath(os.path.join(_ROOT_DIR, relative_path))
        try:
            relative_to_root = os.path.relpath(full_path, _MAYAPY3_DIR)
            inside_root = (relative_to_root != os.pardir and
                           not relative_to_root.startswith(os.pardir + os.sep))
        except ValueError:
            inside_root = False
        if not inside_root:
            raise ValueError(u"第 {} 项的路径超出 MayaPy3 目录".format(index))
        if not full_path.lower().endswith(".py"):
            raise ValueError(u"第 {} 项不是 Python 脚本".format(index))

        entries.append({
            "name": name.strip(),
            "description": description.strip(),
            "relative_path": relative_path.replace("\\", "/"),
            "path": full_path,
        })

    return entries


def refresh(*_args):
    """Reload the JSON registry and rebuild the visible list."""
    script_list = _CONTROLS.get("list")
    if not script_list or not cmds.textScrollList(script_list, exists=True):
        return

    query = ""
    search = _CONTROLS.get("search")
    if search and cmds.textField(search, exists=True):
        query = cmds.textField(search, query=True, text=True).strip().lower()

    cmds.textScrollList(script_list, edit=True, removeAll=True)
    _SCRIPT_ENTRIES.clear()
    try:
        entries = _loadRegistry()
    except Exception as exc:
        traceback.print_exc()
        _showDescription()
        _mayaMessage(u"读取 ScriptLauncher.json 失败: {}".format(exc), error=True)
        return

    for entry in entries:
        searchable = u"{} {} {}".format(
            entry["name"], entry["description"], entry["relative_path"]
        ).lower()
        if query and query not in searchable:
            continue

        # Maya's textScrollList identifies rows by their visible text. Keep labels
        # unique even if two registry entries intentionally share a display name.
        label = entry["name"]
        suffix = 2
        while label in _SCRIPT_ENTRIES:
            label = u"{} ({})".format(entry["name"], suffix)
            suffix += 1
        _SCRIPT_ENTRIES[label] = entry

    if _SCRIPT_ENTRIES:
        cmds.textScrollList(
            script_list,
            edit=True,
            append=list(_SCRIPT_ENTRIES),
        )

    _showDescription()
    total = len(_SCRIPT_ENTRIES)
    _mayaMessage(u"已从 JSON 加载 {} 个脚本，双击执行".format(total))


def _selectedEntry():
    script_list = _CONTROLS.get("list")
    if not script_list or not cmds.textScrollList(script_list, exists=True):
        return None
    selected = cmds.textScrollList(
        script_list, query=True, selectItem=True
    ) or []
    if not selected:
        return None
    return _SCRIPT_ENTRIES.get(selected[0])


def _showDescription(*_args):
    description_control = _CONTROLS.get("description")
    if not description_control or not cmds.scrollField(
            description_control, exists=True):
        return

    entry = _selectedEntry()
    if entry:
        text = entry["description"] or u"（没有描述）"
        text += u"\n\n路径：{}".format(entry["relative_path"])
    else:
        text = u"选择脚本后在这里查看描述。"
    cmds.scrollField(description_control, edit=True, text=text)


def runSelected(*_args):
    """Execute the selected file in a clean ``__main__`` namespace."""
    entry = _selectedEntry()
    if not entry:
        _mayaMessage(u"请先选择一个脚本", error=True)
        return
    path = entry["path"]
    if not os.path.isfile(path):
        _mayaMessage(u"脚本不存在或已被移动: {}".format(path), error=True)
        return

    display_name = entry["name"]
    namespace = {
        "__name__": "__main__",
        "__file__": path,
        "__package__": None,
        "__cached__": None,
    }

    script_folder = os.path.dirname(path)
    inserted_path = script_folder not in sys.path
    if inserted_path:
        sys.path.insert(0, script_folder)

    _mayaMessage(u"正在执行: {}".format(display_name))
    try:
        # Compiling bytes lets Python honor a source file's encoding declaration.
        with open(path, "rb") as source_file:
            # Python 2 implicitly encodes Unicode traceback filenames as ASCII.
            filename = path.encode(sys.getfilesystemencoding()) if sys.version_info[0] == 2 else path
            code = compile(source_file.read(), filename, "exec", dont_inherit=True)
        exec(code, namespace, namespace)
    except Exception:
        traceback.print_exc()
        _mayaMessage(u"执行失败: {}（详情见 Script Editor）".format(display_name), error=True)
        return
    finally:
        if inserted_path:
            try:
                sys.path.remove(script_folder)
            except ValueError:
                pass

    _mayaMessage(u"执行完成: {}".format(display_name))


def _clearSearch(*_args):
    search = _CONTROLS.get("search")
    if search and cmds.textField(search, exists=True):
        cmds.textField(search, edit=True, text="")
    refresh()


def show():
    """Create the launcher window, replacing any previous launcher window."""
    if cmds.window(WINDOW_NAME, exists=True):
        cmds.deleteUI(WINDOW_NAME, window=True)

    window = cmds.window(
        WINDOW_NAME,
        title=WINDOW_TITLE,
        widthHeight=(480, 560),
        sizeable=True,
    )
    form = cmds.formLayout()

    search = cmds.textField(
        placeholderText=u"搜索脚本…",
        changeCommand=refresh,
        enterCommand=refresh,
        alwaysInvokeEnterCommandOnReturn=True,
    )
    clear_button = cmds.button(label=u"清除", width=55, command=_clearSearch)
    refresh_button = cmds.button(label=u"刷新", width=55, command=refresh)

    split_pane = cmds.paneLayout(
        configuration="vertical2",
        paneSize=[(1, 58, 100), (2, 42, 100)],
        separatorThickness=6,
    )
    script_list = cmds.textScrollList(
        allowMultiSelection=False,
        doubleClickCommand=runSelected,
        selectCommand=_showDescription,
        numberOfRows=20,
        font="fixedWidthFont",
    )
    description = cmds.scrollField(
        editable=False,
        wordWrap=True,
        text=u"选择脚本后在这里查看描述。",
    )
    cmds.setParent(form)

    run_button = cmds.button(
        label=u"执行选中脚本",
        height=34,
        command=runSelected,
    )
    status = cmds.text(
        label="",
        align="left",
        height=22,
    )

    margin = 8
    cmds.formLayout(
        form,
        edit=True,
        attachForm=[
            (search, "top", margin),
            (search, "left", margin),
            (clear_button, "top", margin),
            (refresh_button, "top", margin),
            (refresh_button, "right", margin),
            (split_pane, "left", margin),
            (split_pane, "right", margin),
            (run_button, "left", margin),
            (run_button, "right", margin),
            (status, "left", margin),
            (status, "right", margin),
            (status, "bottom", margin),
        ],
        attachControl=[
            (search, "right", margin, clear_button),
            (clear_button, "right", margin, refresh_button),
            (split_pane, "top", margin, search),
            (split_pane, "bottom", margin, run_button),
            (run_button, "bottom", margin, status),
        ],
    )

    _CONTROLS.clear()
    _CONTROLS.update({
        "window": window,
        "search": search,
        "splitPane": split_pane,
        "list": script_list,
        "description": description,
        "status": status,
    })

    cmds.showWindow(window)
    refresh()
    return window


if __name__ == "__main__":
    show()
