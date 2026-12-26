"""Build a Windows x64 portable release from source in a clean staging folder."""
import hashlib
from importlib import metadata
import os
from pathlib import Path
import ast
import shutil
import subprocess
import sys
import tempfile
import zipfile

ROOT = Path(__file__).resolve().parent
source = ast.parse((ROOT/'pad.py').read_text(encoding='utf8'))
VERSION = next(ast.literal_eval(stmt.value) for stmt in source.body
               if isinstance(stmt, ast.Assign) and isinstance(stmt.targets[0], ast.Name)
               and stmt.targets[0].id == 'VERSION')
STEM = f'Soundpad-v{VERSION}-windows-x64'
FFMPEG = ROOT / 'app/tools/ffmpeg.exe'


def prepare():
    wheel = metadata.distribution('imageio-ffmpeg')
    binaries = [wheel.locate_file(f) for f in wheel.files
                if str(f).startswith('imageio_ffmpeg/binaries/ffmpeg-') and str(f).endswith('.exe')]
    if len(binaries) != 1:
        raise RuntimeError('Expected a single Windows FFmpeg binary.')
    FFMPEG.parent.mkdir(parents=True, exist_ok=True)
    if not FFMPEG.exists():
        shutil.copyfile(binaries[0], FFMPEG)
    elif digest(FFMPEG) != digest(binaries[0]):
        raise RuntimeError('Different FFmpeg already present. Build from a fresh checkout.')
    subprocess.run([FFMPEG,'-version'], check=True, stdout=subprocess.DEVNULL, timeout=20)


def digest(path):
    with path.open('rb') as src:
        return hashlib.file_digest(src,'sha256').hexdigest()


def include_notices(app):
    dest = app/'notices'
    shutil.copytree(ROOT/'notices', dest)
    shutil.copyfile(Path(sys.base_prefix)/'LICENSE.txt', dest/'Python.txt')
    for name in ('numpy','pyinstaller','cffi','soundfile','sounddevice','typing-extensions',
                 'shiboken6','PySide6-Essentials','imageio-ffmpeg'):
        dist = metadata.distribution(name)
        for f in dist.files:
            if not (f.name.lower().startswith(('copying','license')) or 'licenses' in f.parts):
                continue
            if '..' in f.parts or f.is_absolute() or f.name.startswith('LicenseRef-Qt-Commercial'):
                continue
            target = dest/name/f
            target.parent.mkdir(parents=True,exist_ok=True)
            shutil.copyfile(dist.locate_file(f), target)
    for doc in ('README.md','THIRD_PARTY.md','CHANGELOG.md'):
        shutil.copyfile(ROOT/doc,app/doc)


def check_package(archive, folder):
    with zipfile.ZipFile(archive) as z:
        for entry in z.namelist():
            p = Path(entry)
            if (p.name.lower() in ('library.json','soundpad.lock') or 'sounds' in p.parts
                    or p.suffix.lower() in ('.mp3','.mp4','.flac','.wav','.ogg','.mkv','.webm','.mov')):
                raise RuntimeError(f'Unexpected data in distribution: {p}')
        z.extractall(folder)
    app = folder/'Soundpad'
    env = os.environ.copy()
    for key in ('PYTHONPATH','PYTHONHOME','QT_PLUGIN_PATH','QT_QPA_PLATFORM_PLUGIN_PATH'):
        env.pop(key,None)
    env['PATH'] = os.pathsep.join([os.environ['SystemRoot']+r'\System32', os.environ['SystemRoot']])
    subprocess.run([app/'Soundpad.exe','--smoke-test'], cwd=folder,env=env,check=True,timeout=50)
    subprocess.run([app/'app/tools/ffmpeg.exe','-version'], cwd=folder,env=env,
                   stdout=subprocess.DEVNULL,check=True,timeout=15)


def build():
    if sys.platform != 'win32' or sys.maxsize < 2**32:
        raise SystemExit('Use Windows x64 with 64-bit Python.')
    prepare()
    if sys.argv[1:] == ['--prepare']:
        return
    subprocess.run([sys.executable,'-m','unittest','discover','-v'],cwd=ROOT,check=True)
    dist = ROOT/'dist'
    dist.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='sp-build-') as td:
        temp = Path(td)
        subprocess.run([sys.executable,'-m','PyInstaller','--noconfirm','--windowed','--onedir',
                        '--contents-directory','app','--name','Soundpad','--icon',ROOT/'pad.ico',
                        '--distpath',temp/'out','--workpath',temp/'work','--specpath',temp,
                        '--noupx','--log-level','WARN',ROOT/'pad.py'],cwd=ROOT,check=True)
        app = temp/'out/Soundpad'
        (app/'app/tools').mkdir(parents=True,exist_ok=True)
        shutil.copyfile(FFMPEG,app/'app/tools/ffmpeg.exe')
        include_notices(app)
        archive = temp/(STEM+'.zip')
        with zipfile.ZipFile(archive,'w',compression=zipfile.ZIP_DEFLATED,compresslevel=6) as z:
            for f in sorted(app.rglob('*')):
                if f.is_file():
                    z.write(f,f.relative_to(app.parent))
        check_package(archive,temp/'Проверка запуска')
        sha=digest(archive)
        shutil.copyfile(archive,dist/archive.name)
        (dist/(archive.name+'.sha256')).write_text(f'{sha}  {archive.name}\n',encoding='ascii')
        print(f'PASS  {archive.name}  {sha}')


if __name__=='__main__':
    build()
