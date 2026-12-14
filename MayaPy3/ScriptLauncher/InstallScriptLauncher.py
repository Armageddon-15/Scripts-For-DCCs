"""Install the MayaPy3 script launcher on an ``AA01`` Maya shelf.

Drag this file into a running Maya viewport. The installer creates the AA01
shelf when necessary and adds one button that opens ``ScriptLauncher.py``.
Running this file from Maya's Python Script Editor performs the same install.
"""

# Keep this drag-and-drop entry point ASCII-only so saving it as either UTF-8
# or a Windows ANSI code page cannot break Python's source decoding.
# Unicode escapes preserve the Chinese UI strings at runtime.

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
        om.MGlobal.displayInfo(message)
    except Exception:
        print(message)


def _displayError(message):
    """Show an installation error in Maya."""
    try:
        import maya.api.OpenMaya as om
        om.MGlobal.displayError(message)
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
        "import maya.cmds as cmds\n"
        "_slModuleRoot = cmds.moduleInfo(moduleName={!r}, path=True)\n"
        "_slLauncher = os.path.join("
        "_slModuleRoot, 'ScriptLauncher', 'ScriptLauncher.py')\n"
        "_slGlobals = dict(__file__=_slLauncher, __name__='__main__')\n"
        "with open(_slLauncher, 'rb') as _slFile:\n"
        "    _slCode = compile(_slFile.read(), 'ScriptLauncher.py', 'exec', 0, True)\n"
        "exec(_slCode, _slGlobals, _slGlobals)"
    ).format(MODULE_NAME)


def install(*_args):
    """Create the AA01 shelf and add the launcher button once."""
    if not os.path.isfile(_LAUNCHER_PATH):
        _displayError(u"\u627e\u4e0d\u5230\u542f\u52a8\u5668: {}".format(_LAUNCHER_PATH))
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
            annotation=u"\u6253\u5f00 MayaPy3 \u811a\u672c\u542f\u52a8\u5668",
            sourceType="python",
            command=_launcherCommand(),
        )
        cmds.tabLayout(shelfTop, edit=True, selectTab=shelf)
        mel.eval("saveAllShelves $gShelfTopLevel;")
        _displayInfo(
            u"AA01 Shelf \u4e2d\u5df2\u7ecf\u5b58\u5728 ScriptLauncher\uff0c"
            u"\u6309\u94ae\u540d\u79f0\u5df2\u66f4\u65b0\u3002"
        )
        return True

    cmds.shelfButton(
        parent=shelf,
        label=BUTTON_NAME,
        imageOverlayLabel=BUTTON_ICON_LABEL,
        annotation=u"\u6253\u5f00 MayaPy3 \u811a\u672c\u542f\u52a8\u5668",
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
        _displayError(
            u"\u6309\u94ae\u5df2\u521b\u5efa\uff0c\u4f46\u4fdd\u5b58 Shelf "
            u"\u5931\u8d25: {}".format(exc)
        )
        return False

    _displayInfo(
        u"\u5df2\u5c06\u811a\u672c\u542f\u52a8\u5668\u5b89\u88c5\u5230 "
        u"AA01 Shelf\u3002"
    )
    return True


def onMayaDroppedPythonFile(*_args):
    """Maya callback invoked when this installer is dragged into the viewport."""
    install()


if __name__ == "__main__":
    install()
