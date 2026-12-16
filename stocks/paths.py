"""程序在哪儿：PyInstaller 打包成 exe 以后，可写的东西（data/ 数据目录、config.ini、日志、随包带着的 KuroCat）
要挨着 exe 放（安装目录）；从源码跑的时候，就挨着代码放（项目目录）。
"""
import os
import sys


def base_dir():
    """可写的根目录：KuroCat.app 通过 KUROCAT_STOCKS_DATA 指到 Application Support，
    PyInstaller 打包后是 exe 旁边，从源码跑就是代码所在目录。"""
    override = os.environ.get("KUROCAT_STOCKS_DATA", "").strip()
    if override:
        os.makedirs(override, exist_ok=True)
        return override
    if getattr(sys, "frozen", False):
        return os.path.dirname(sys.executable)
    return os.path.dirname(os.path.abspath(__file__))
