"""Make dist\\SugmaBoard.exe: one file, no console, its own name and icon, so Windows, its notifications
and Task Manager say Sugma Board instead of Python. Needs: pip install -r requirements.txt"""
import importlib.metadata
import os
import runpy
import subprocess
import sys

from PIL import Image, ImageDraw

here = os.path.dirname(os.path.abspath(__file__))
work = os.path.join(here, 'build')
app = runpy.run_path(os.path.join(here, 'batt.pyw'))
app['selftest']()  # never ship a build whose key logic is broken
os.makedirs(work, exist_ok=True)

# The tray's charging bolt on a dark tile, drawn large and scaled down so every size is smooth.
big = Image.new('RGBA', (1024, 1024))
d = ImageDraw.Draw(big)
d.rounded_rectangle((32, 32, 991, 991), 224, fill=(28, 28, 30))
pts = [(128 + x * 24, 128 + y * 24) for x, y in app['BOLT']]
d.polygon(pts, fill='white')
d.line(pts + pts[:1], fill='white', width=40, joint='curve')  # rounded corners, as in the tray
ico = os.path.join(work, 'app.ico')
big.save(ico, sizes=[(n, n) for n in (16, 20, 24, 32, 40, 48, 64, 128, 256)])

ver = os.path.join(work, 'version.txt')
v = app['__version__']
quad = tuple(int(i) for i in v.split('.')) + (0,)  # '1.1.0' -> (1, 1, 0, 0)
with open(ver, 'w', newline='\n') as f:
    f.write(f"""VSVersionInfo(
  ffi=FixedFileInfo(filevers={quad}, prodvers={quad}),
  kids=[StringFileInfo([StringTable('040904B0', [
    StringStruct('FileDescription', 'Sugma Board'),
    StringStruct('ProductName', 'Sugma Board'),
    StringStruct('FileVersion', '{v}'),
    StringStruct('ProductVersion', '{v}'),
    StringStruct('InternalName', 'SugmaBoard'),
    StringStruct('OriginalFilename', 'SugmaBoard.exe')])]),
    VarFileInfo([VarStruct('Translation', [1033, 1200])])])
""")

# The licences of everything inside the exe, for About > View Licenses. Python's and Pillow's files cover the
# libraries those two bundle (OpenSSL, libffi, FreeType and so on).
def licences(name):
    dist = importlib.metadata.distribution(name)
    files = [dist.locate_file(f) for f in dist.files if f.name.upper().startswith(('LICENSE', 'COPYING'))]
    assert files, f'{name} has no licence file'  # never ship an exe without them
    return f'{name} {dist.version}', files


notices = os.path.join(work, 'LICENSES.txt')
parts = [('Sugma Board ' + v, [os.path.join(here, 'LICENSE')]),
         ('Python ' + sys.version.split()[0], [os.path.join(sys.base_prefix, 'LICENSE.txt')]),
         *map(licences, ('pystray', 'hidapi', 'pillow', 'six', 'pyinstaller'))]
with open(notices, 'w', encoding='utf-8') as f:
    f.write('Sugma Board is built from the software below. Thank you to everyone who made it.\n\n'
            'pystray is used under the GNU LGPL, version 3. To use a changed pystray, install yours and run build.py\n'
            'from https://github.com/codeNinja62/sugma-board.\n')
    for title, files in parts:
        f.write(f'\n\n{"=" * 78}\n{title}\n{"=" * 78}\n')
        for path in files:
            with open(path, encoding='utf-8') as text:
                f.write('\n' + text.read())

# shortcut: unsigned, so SmartScreen warns on first run from a download; sign it (Azure Trusted Signing or an
# OV certificate) before handing it out widely.
subprocess.run([sys.executable, '-m', 'PyInstaller', '--noconfirm', '--onefile', '--noconsole',
                '--name', 'SugmaBoard', '--icon', ico, '--version-file', ver,
                '--hidden-import', 'pystray._win32', '--add-data', f'{notices}{os.pathsep}.',
                '--distpath', os.path.join(here, 'dist'), '--workpath', work, '--specpath', work,
                os.path.join(here, 'batt.pyw')], check=True)
print('built', os.path.join(here, 'dist', 'SugmaBoard.exe'))
