"""Install the MayaPy3 script launcher on an ``AA01`` Maya shelf.

Drag this file into a running Maya viewport. The installer creates the AA01
shelf when necessary and adds one button that opens ``ScriptLauncher.py``.
Running this file from Maya's Python Script Editor performs the same install.
"""

from __future__ import absolute_import, print_function

import os

import maya.cmds as cmds
import maya.mel as mel


SHELF_NAME = "AA01"
MODULE_NAME = "MayaPy3"
BUTTON_DOC_TAG = "AA01/ScriptLauncher"
BUTTON_NAME = "ScriptLauncher"
BUTTON_ICON_LABEL = "SLGui"

_ROOT_DIR = os.path.dirname(os.path.abspath(__file__))
_LAUNCHER_PATH = os.path.join(_ROOT_DIR, "ScriptLauncher.py")


def _displayInfo(message):
    """Show an installation message in Maya."""
    try:
        import maya.api.OpenMaya as om
        om.MGlobal.displayInfo(str(message))
    except Exception:
        print(message)


def _displayError(message):
    """Show an installation error in Maya."""
    try:
        import maya.api.OpenMaya as om
        om.MGlobal.displayError(str(message))
    except Exception:
        print(message)


def _shelfTopLevel():
    """Return Maya's main shelf tab layout."""
    return mel.eval("$scriptLauncherShelfTop = $gShelfTopLevel")


def _findShelf(shelfTop):
    """Return the existing AA01 shelf layout, or ``None``."""
    shelves = cmds.tabLayout(shelfTop, query=True, childArray=True) or []
    for shelf in shelves:
        if shelf.rsplit("|", 1)[-1] == SHELF_NAME:
            return shelf
    return None


def _findLauncherButton(shelf):
    """Return the existing launcher shelf button, or ``None``."""
    children = cmds.shelfLayout(shelf, query=True, childArray=True) or []
    for child in children:
        try:
            if cmds.shelfButton(child, query=True, docTag=True) == BUTTON_DOC_TAG:
                return child
        except RuntimeError:
            # A shelf can also contain separators and other non-button controls.
            continue
    return None


def _launcherCommand():
    """Build a portable shelf command resolved through Maya's module path."""
    return (
        "import os\n"
        "import runpy\n"
        "import maya.cmds as cmds\n"
        "_slModuleRoot = cmds.moduleInfo(moduleName={!r}, path=True)\n"
        "_slLauncher = os.path.join("
        "_slModuleRoot, 'ScriptLauncher', 'ScriptLauncher.py')\n"
        "runpy.run_path(_slLauncher, run_name='__main__')"
    ).format(MODULE_NAME)


def install(*_args):
    """Create the AA01 shelf and add the launcher button once."""
    if not os.path.isfile(_LAUNCHER_PATH):
        _displayError(u"找不到启动器: {}".format(_LAUNCHER_PATH))
        return False

    shelfTop = _shelfTopLevel()
    shelf = _findShelf(shelfTop)
    if shelf is None:
        shelf = cmds.shelfLayout(SHELF_NAME, parent=shelfTop)

    launcherButton = _findLauncherButton(shelf)
    if launcherButton:
        cmds.shelfButton(
            launcherButton,
            edit=True,
            label=BUTTON_NAME,
            imageOverlayLabel=BUTTON_ICON_LABEL,
            annotation=u"打开 MayaPy3 脚本启动器",
            sourceType="python",
            command=_launcherCommand(),
        )
        cmds.tabLayout(shelfTop, edit=True, selectTab=shelf)
        mel.eval("saveAllShelves $gShelfTopLevel;")
        _displayInfo(u"AA01 Shelf 中已经存在 ScriptLauncher，按钮名称已更新。")
        return True

    cmds.shelfButton(
        parent=shelf,
        label=BUTTON_NAME,
        imageOverlayLabel=BUTTON_ICON_LABEL,
        annotation=u"打开 MayaPy3 脚本启动器",
        image1="pythonFamily.png",
        style="iconOnly",
        sourceType="python",
        command=_launcherCommand(),
        docTag=BUTTON_DOC_TAG,
    )
    cmds.tabLayout(shelfTop, edit=True, selectTab=shelf)

    # Persist the new shelf/button to the user's Maya shelf files.
    try:
        mel.eval("saveAllShelves $gShelfTopLevel;")
    except Exception as exc:
        _displayError(u"按钮已创建，但保存 Shelf 失败: {}".format(exc))
        return False

    _displayInfo(u"已将脚本启动器安装到 AA01 Shelf。")
    return True


def onMayaDroppedPythonFile(*_args):
    """Maya callback invoked when this installer is dragged into the viewport."""
    install()


if __name__ == "__main__":
    install()
