"""Lint workflow syntax/expressions with a checksum-pinned actionlint binary."""

from hashlib import sha256
from pathlib import Path
import platform
import subprocess
import tarfile
from tempfile import TemporaryDirectory
from urllib.request import urlopen
import zipfile

ROOT = Path(__file__).resolve().parents[1]
VERSION = '1.7.12'
ARCHIVES = {
    'Windows': ('windows_amd64.zip', '6e7241b51e6817ea6a047693d8e6fed13b31819c9a0dd6c5a726e1592d22f6e9'),
    'Linux': ('linux_amd64.tar.gz', '8aca8db96f1b94770f1b0d72b6dddcb1ebb8123cb3712530b08cc387b349a3d8'),
}


def main():
    if platform.machine().lower() not in {'amd64', 'x86_64'} or platform.system() not in ARCHIVES:
        raise SystemExit('Install actionlint on this platform and run it against .github/workflows/ci.yml.')
    archive_name, digest = ARCHIVES[platform.system()]
    url = f'https://github.com/rhysd/actionlint/releases/download/v{VERSION}/actionlint_{VERSION}_{archive_name}'
    with TemporaryDirectory(prefix='job-tracker-actionlint-') as directory:
        directory = Path(directory)
        with urlopen(url, timeout=30) as response:
            payload = response.read(16 * 1024 * 1024 + 1)
        if len(payload) > 16 * 1024 * 1024 or sha256(payload).hexdigest() != digest:
            raise SystemExit('actionlint download failed checksum/size verification.')
        archive = directory / archive_name
        archive.write_bytes(payload)
        executable = directory / ('actionlint.exe' if platform.system() == 'Windows' else 'actionlint')
        if archive_name.endswith('.zip'):
            with zipfile.ZipFile(archive) as source:
                executable.write_bytes(source.read(executable.name))
        else:
            with tarfile.open(archive) as source:
                executable.write_bytes(source.extractfile(executable.name).read())
            executable.chmod(0o700)
        return subprocess.run([str(executable), '-color', '-shellcheck=', '.github/workflows/ci.yml'], cwd=ROOT).returncode


if __name__ == '__main__':
    raise SystemExit(main())
