# -*- coding: utf-8 -*-
"""Install MayaPy3 by dropping this file into Maya's viewport.

The installer writes ``Armageddon.mod`` to Maya's user module directory and
adds an ``ARMW_GUI`` Python button to the end of the shelf currently visible
in Maya. It may also be executed from Maya's Python Script Editor.
"""

from __future__ import absolute_import, print_function

import io
import os
import re
import sys

import maya.cmds as cmds
import maya.mel as mel


MODULE_NAME = "MayaPy3"
MODULE_VERSION = "0.0.2"
MODULE_FILE_NAME = "Armageddon.mod"

BUTTON_LABEL = "ARMW_GUI"
BUTTON_TOOLTIP = "ARMW"
BUTTON_DOC_TAG = "MayaPy3/ARMW_GUI"

_MODULE_ROOT = os.path.dirname(os.path.abspath(__file__))


def _display_info(message):
    """Write an informational message to Maya and the Script Editor."""
    try:
        import maya.api.OpenMaya as om

        om.MGlobal.displayInfo(message)
    except Exception:
        print(message)


def _display_warning(message):
    """Write a warning without depending on Maya's UI language."""
    try:
        cmds.warning(message)
    except Exception:
        print(message)


def _display_error(message):
    """Write an installation error to Maya and the Script Editor."""
    try:
        import maya.api.OpenMaya as om

        om.MGlobal.displayError(message)
    except Exception:
        print(message)


def _module_file_path():
    """Return the locale- and platform-independent user module file path."""
    # Do not build this from ~/Documents: that directory is localized and is
    # different on Windows, macOS, and Linux. Maya returns its real user root.
    user_maya_dir = os.path.normpath(cmds.internalVar(userAppDir=True))
    modules_dir = os.path.join(user_maya_dir, "modules")
    if not os.path.isdir(modules_dir):
        os.makedirs(modules_dir)
    return os.path.join(modules_dir, MODULE_FILE_NAME)


def _module_line():
    """Build a .mod entry using separators understood on every platform."""
    module_root = os.path.normpath(_MODULE_ROOT).replace("\\", "/")
    return "+ {0} {1} {2}".format(MODULE_NAME, MODULE_VERSION, module_root)


def _write_module_file():
    """Create or update MayaPy3's entry while preserving unrelated entries."""
    module_file = _module_file_path()
    old_lines = []
    if os.path.isfile(module_file):
        try:
            with io.open(module_file, "r", encoding="utf-8-sig") as stream:
                old_lines = stream.read().splitlines()
        except UnicodeDecodeError:
            # Older Windows Maya installs may have produced an ANSI .mod file.
            with io.open(
                module_file, "r", encoding=sys.getfilesystemencoding()
            ) as stream:
                old_lines = stream.read().splitlines()

    module_entry = re.compile(
        r"^\s*\+\s+{0}\s+".format(re.escape(MODULE_NAME))
    )
    new_lines = []
    inserted = False
    for line in old_lines:
        if module_entry.match(line):
            if not inserted:
                new_lines.append(_module_line())
                inserted = True
            continue
        new_lines.append(line)
    if not inserted:
        new_lines.append(_module_line())

    with io.open(module_file, "w", encoding="utf-8", newline="\n") as stream:
        stream.write(u"\n".join(new_lines).rstrip() + u"\n")
    return module_file


def _shelf_top_level():
    """Return Maya's shelf tab layout without assuming a localized UI name."""
    return mel.eval("$armwShelfTopLevel = $gShelfTopLevel")


def _visible_shelf(shelf_top):
    """Return the currently selected (therefore visible) shelf layout."""
    shelf = cmds.tabLayout(shelf_top, query=True, selectTab=True)
    if shelf:
        return shelf

    shelves = cmds.tabLayout(shelf_top, query=True, childArray=True) or []
    if shelves:
        return shelves[-1]
    raise RuntimeError("Maya shelf UI is unavailable")


def _remove_old_button(shelf_top):
    """Remove only buttons previously created by this installer."""
    shelves = cmds.tabLayout(shelf_top, query=True, childArray=True) or []
    for shelf in shelves:
        children = cmds.shelfLayout(shelf, query=True, childArray=True) or []
        for child in children:
            try:
                is_ours = (
                    cmds.shelfButton(child, query=True, docTag=True)
                    == BUTTON_DOC_TAG
                )
            except RuntimeError:
                # Shelves may also contain separators and other controls.
                continue
            if is_ours:
                cmds.deleteUI(child)


def _shelf_command():
    """Build the Python command stored on the shelf button."""
    # getModulePath works after Maya has discovered the .mod file (normally
    # after restart). The absolute fallback also makes the button work at once.
    return (
        "import os\n"
        "import sys\n"
        "import maya.cmds as cmds\n"
        "try:\n"
        "    _armwRoot = (cmds.getModulePath(moduleName={!r}) "
        "or {!r})\n"
        "except Exception:\n"
        "    _armwRoot = {!r}\n"
        "_armwPlugins = os.path.join(_armwRoot, 'plug-ins')\n"
        "if _armwPlugins not in sys.path:\n"
        "    sys.path.insert(0, _armwPlugins)\n"
        "import armageddon.MainWindow as armw\n"
        "armw.show()"
    ).format(
        MODULE_NAME,
        os.path.normpath(_MODULE_ROOT),
        os.path.normpath(_MODULE_ROOT),
    )


def _add_shelf_button():
    """Append the ARMW_GUI Python button to Maya's visible shelf."""
    shelf_top = _shelf_top_level()
    shelf = _visible_shelf(shelf_top)

    # Recreate our own existing button so it is guaranteed to be last.
    _remove_old_button(shelf_top)
    button = cmds.shelfButton(
        parent=shelf,
        label=BUTTON_LABEL,
        annotation=BUTTON_TOOLTIP,
        imageOverlayLabel=BUTTON_TOOLTIP,
        image1="pythonFamily.png",
        style="iconOnly",
        sourceType="python",
        command=_shelf_command(),
        docTag=BUTTON_DOC_TAG,
    )
    cmds.tabLayout(shelf_top, edit=True, selectTab=shelf)
    mel.eval("saveAllShelves $gShelfTopLevel;")
    return button, shelf.rsplit("|", 1)[-1]


def _compatibility_warnings():
    """Report deviations from the Maya 2024/Python 3.10 README target."""
    warnings = []
    maya_version = str(cmds.about(version=True))
    version_match = re.match(r"^(\d{4})", maya_version)
    maya_year = int(version_match.group(1)) if version_match else None

    if maya_year != 2024:
        warnings.append(
            "README targets Maya 2024; current Maya is {0}.".format(
                maya_version
            )
        )
    if sys.version_info[:2] != (3, 10):
        warnings.append(
            "README targets Python 3.10; current Python is {0}.{1}.".format(
                sys.version_info[0], sys.version_info[1]
            )
        )

    try:
        __import__("PySide2")
    except Exception:
        warnings.append(
            "PySide2 is unavailable; the current ARMW GUI cannot start on "
            "this Maya/Qt version."
        )

    try:
        __import__("pymel.core")
    except Exception:
        warnings.append("PyMEL is unavailable; install it before using ARMW_GUI.")

    return warnings


def install(*_args):
    """Register the module and append ARMW_GUI to the visible Maya shelf."""
    try:
        module_file = _write_module_file()
        _button, shelf_name = _add_shelf_button()
    except Exception as exc:
        _display_error(u"ARMW 安装失败 / installation failed: {0}".format(exc))
        return False

    _display_info(
        u"ARMW 安装完成：{0}；ARMW_GUI 已添加到 Shelf “{1}”末尾。".format(
            module_file, shelf_name
        )
    )
    for warning in _compatibility_warnings():
        _display_warning(u"ARMW compatibility warning: {0}".format(warning))
    return True


def onMayaDroppedPythonFile(*_args):
    """Callback invoked by Maya when this file is dropped into the viewport."""
    install()


if __name__ == "__main__":
    install()
