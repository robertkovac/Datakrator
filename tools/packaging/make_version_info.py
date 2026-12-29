"""The version information of Datakrator.exe (Properties ▸ Details) for PyInstaller: version_info.txt

    python tools/packaging/make_version_info.py 1.56.0
"""
import os
import sys

TEMPLATE = """VSVersionInfo(
  ffi=FixedFileInfo(filevers={t}, prodvers={t}, mask=0x3f, flags=0x0, OS=0x40004, fileType=0x1, subtype=0x0, date=(0, 0)),
  kids=[
    StringFileInfo([StringTable('040904B0', [
      StringStruct('CompanyName', 'Robert Kovač'),
      StringStruct('FileDescription', 'Datakrator'),
      StringStruct('FileVersion', '{v}'),
      StringStruct('InternalName', 'Datakrator'),
      StringStruct('LegalCopyright', '© 2026 Robert Kovač'),
      StringStruct('OriginalFilename', 'Datakrator.exe'),
      StringStruct('ProductName', 'Datakrator'),
      StringStruct('ProductVersion', '{v}')])]),
    VarFileInfo([VarStruct('Translation', [1033, 1200])])
  ]
)
"""


def main(version: str) -> str:
    nums = [int(x) for x in (version.split(".") + ["0"] * 4)[:4]]
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "version_info.txt")
    with open(path, "w", encoding="utf-8") as f:
        f.write(TEMPLATE.format(t=tuple(nums), v=version))
    return path


if __name__ == "__main__":
    print(main(sys.argv[1] if len(sys.argv) > 1 else "0.0.0"))
