# Python Script for Houdini

嗯，目前还没用过houdini的api，不过总会用到的嘛，先配好环境


## 在 Visual Studio Code 中搭建能使用 Houdini api的 python环境

相比用pycharm，vscode搭还是非常简单的，贴两个链接

[python2时期](https://jurajtomori.wordpress.com/2018/02/20/houdini-tip-using-hou-module-in-visual-studio-code/)

[python3时期](https://jtomori.github.io/2022/2022-07-07.html)

# 安装HdaTool

HdaTool 放了一些感觉有用的hda，可以理解为Lab

## 选择版本

版本选择通过[InstallVersion](./InstallVersion.txt)修改，每行一个版本。 版本号后面空上一格可以写自定义的路径，默认路径是

    "$env:USERPROFILE\Documents\houdini版本号"

## 安装

执行 [Register-HdaTools](./Register-HdaTools.ps1)
