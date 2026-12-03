"""Make dist\\MagicKeyboardBattery.exe: one file, no console, its own name and icon, so Windows, its notifications
and Task Manager say Magic Keyboard Battery instead of Python. Needs: pip install -r requirements.txt"""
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
    StringStruct('FileDescription', 'Magic Keyboard Battery'),
    StringStruct('ProductName', 'Magic Keyboard Battery'),
    StringStruct('FileVersion', '{v}'),
    StringStruct('ProductVersion', '{v}'),
    StringStruct('InternalName', 'MagicKeyboardBattery'),
    StringStruct('OriginalFilename', 'MagicKeyboardBattery.exe')])]),
    VarFileInfo([VarStruct('Translation', [1033, 1200])])])
""")

# shortcut: unsigned, so SmartScreen warns on first run from a download; sign it (Azure Trusted Signing or an
# OV certificate) before handing it out widely.
subprocess.run([sys.executable, '-m', 'PyInstaller', '--noconfirm', '--onefile', '--noconsole',
                '--name', 'MagicKeyboardBattery', '--icon', ico, '--version-file', ver,
                '--hidden-import', 'pystray._win32',
                '--distpath', os.path.join(here, 'dist'), '--workpath', work, '--specpath', work,
                os.path.join(here, 'batt.pyw')], check=True)
print('built', os.path.join(here, 'dist', 'MagicKeyboardBattery.exe'))
