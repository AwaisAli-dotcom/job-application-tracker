"""Audit installed project dependency graphs, separately from unrelated packages."""

import argparse
from importlib.metadata import distribution
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

from packaging.requirements import Requirement
from packaging.utils import canonicalize_name

ROOT = Path(__file__).resolve().parents[1]


def roots(path):
    result = []
    for line in path.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith('#'):
            continue
        if path.name == 'requirements.txt' and line.startswith('-'):
            raise RuntimeError('Vercel runtime requirements must be flat; do not use -r/-c includes or pip options.')
        if line.startswith('-c '):
            continue
        if line.startswith('-r '):
            result.extend(roots(path.parent / line[3:]))
        else:
            requirement = Requirement(line)
            if path.name == 'requirements.txt':
                pins = list(requirement.specifier)
                if requirement.url or requirement.marker or len(pins) != 1 or pins[0].operator != '==' or '*' in pins[0].version:
                    raise RuntimeError('Pin each runtime dependency to one exact version for reproducible Vercel builds.')
            if requirement.marker is None or requirement.marker.evaluate():
                result.append(requirement)
    return result


def installed_graph(path):
    pending = roots(path)
    extras, processed, versions = {}, {}, {}
    while pending:
        requirement = pending.pop()
        name = canonicalize_name(requirement.name)
        selected = extras.setdefault(name, set())
        selected.update(requirement.extras)
        state = frozenset(selected)
        package = distribution(name)
        if requirement.specifier and not requirement.specifier.contains(package.version):
            raise RuntimeError(f'Installed {name} does not match the project requirement.')
        if processed.get(name) == state:
            continue
        processed[name] = state
        versions[name] = package.version
        for value in package.requires or []:
            child = Requirement(value)
            if child.marker is None or any(child.marker.evaluate({'extra': extra}) for extra in {'', *selected}):
                pending.append(child)
    return versions


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('scope', choices=['runtime', 'development', 'ci'])
    arguments = parser.parse_args()
    runtime = installed_graph(ROOT / 'requirements.txt')
    declared = {canonicalize_name(requirement.name) for requirement in roots(ROOT / 'requirements.txt')}
    if set(runtime) != declared:
        raise RuntimeError('List every runtime transitive dependency in the flat requirements.txt manifest.')
    versions = runtime
    if arguments.scope in {'development', 'ci'}:
        development = installed_graph(ROOT / 'requirements-dev.txt')
        versions = {name: version for name, version in development.items() if name not in runtime}
    if arguments.scope == 'ci':
        tooling = installed_graph(ROOT / 'requirements-ci.txt')
        versions = {name: version for name, version in tooling.items() if name not in development}
    print(f'Auditing {arguments.scope}: {len(versions)} installed packages.', flush=True)
    with TemporaryDirectory(prefix='job-tracker-audit-') as directory:
        requirements = Path(directory) / 'requirements.txt'
        requirements.write_text('\n'.join(f'{name}=={version}' for name, version in sorted(versions.items())))
        return subprocess.run([
            sys.executable, '-m', 'pip_audit', '--requirement', str(requirements),
            '--no-deps', '--disable-pip', '--progress-spinner', 'off', '--timeout', '20',
        ]).returncode


if __name__ == '__main__':
    raise SystemExit(main())
