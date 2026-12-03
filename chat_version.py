"""Shared display version and Windows executable metadata."""

VERSION = '1.3.0'


def write_windows_resource(path):
    from pathlib import Path

    numeric = tuple(map(int, VERSION.split('.'))) + (0,)
    Path(path).write_text(f"""VSVersionInfo(
  ffi=FixedFileInfo(filevers={numeric}, prodvers={numeric}, mask=0x3f, flags=0,
                    OS=0x40004, fileType=1, subtype=0, date=(0, 0)),
  kids=[
    StringFileInfo([StringTable('040904b0', [
      StringStruct('CompanyName', 'FiredUpLynx'),
      StringStruct('FileDescription', 'FiredUpLynx Stream Chat'),
      StringStruct('FileVersion', '{VERSION}.0'),
      StringStruct('InternalName', 'FiredUpLynx Stream Chat'),
      StringStruct('OriginalFilename', 'FiredUpLynx-Stream-Chat-Windows-x64.exe'),
      StringStruct('ProductName', 'FiredUpLynx Stream Chat'),
      StringStruct('ProductVersion', '{VERSION}')
    ])]),
    VarFileInfo([VarStruct('Translation', [1033, 1200])])
  ]
)""", encoding='utf-8')


if __name__ == '__main__':
    import sys
    write_windows_resource(sys.argv[1])
    print(VERSION)
