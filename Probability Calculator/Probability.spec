from PyInstaller.utils.hooks import collect_submodules

a = Analysis(["Probability.py"], hiddenimports=collect_submodules("textual.widgets"),
             excludes=["tkinter", "unittest", "pytest"])
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, a.binaries, a.datas, name="Probability",
          console=True, upx=False, icon="probability.ico")
