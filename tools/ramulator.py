"""Locate the Ferrandi Ramulator installations consumed by MDPI and Verilator."""
import argparse
import json
import os
from pathlib import Path

from tools.golden import file_digest


ROOT = Path(__file__).resolve().parents[1]
API_VERSION = '2.1'


def library_candidates(prefix):
    return [
        prefix / 'lib/libramulator.so',
        prefix / 'lib64/libramulator.so',
        *sorted((prefix / 'lib').glob('*/libramulator.so')),
    ]


def require_headers(prefix):
    include = prefix / 'include/ramulator'
    if not all((include / header).is_file() for header in (
        'base/config.h', 'frontend/i_frontend.h', 'bambu/legacy_config.h',
    )):
        raise ValueError(f'Ferrandi Ramulator {API_VERSION} headers missing in {include}; check RAMULATOR2_DIR')


def installed_library(prefix, libdir=None):
    candidates = [Path(libdir) / 'libramulator.so'] if libdir else library_candidates(prefix)
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    raise ValueError(f'libramulator.so missing in {libdir or prefix}; check RAMULATOR2_DIR and RAMULATOR2_LIBDIR')


def require_mdpi_driver(prefix):
    driver = Path(prefix) / 'share/panda/libmdpi/mdpi_driver.cpp'
    if not driver.is_file() or 'bambu/legacy_config.h' not in driver.read_text(encoding='utf-8'):
        raise ValueError(f'Installed Bambu MDPI does not support Ramulator {API_VERSION}: {driver}')


def pinned_ramulator():
    return json.loads((ROOT / 'fpga/toolchain.json').read_text())['ramulator2']


def verify_install(prefix, libdir=None, receipt=None):
    """Return an audited library and its provenance before a simulator starts."""
    prefix = Path(prefix).resolve()
    require_headers(prefix)
    library = installed_library(prefix, Path(libdir).resolve() if libdir else None)
    selected = pinned_ramulator()
    if selected['version'] != API_VERSION:
        raise ValueError('The repository Ramulator API and dependency pin disagree')
    fingerprint = file_digest(library)
    path = receipt or os.environ.get('FPGA_RAMULATOR_RECEIPT')
    if not path and (prefix / 'ramulator-receipt.json').is_file():
        path = prefix / 'ramulator-receipt.json'
    if path:
        path = Path(path).resolve()
        evidence = json.loads(path.read_text())
        if (not isinstance(evidence, dict)
                or evidence.get('repository') != selected['repository']
                or evidence.get('version', API_VERSION) != API_VERSION
                or evidence.get('revision') != selected['revision']):
            raise ValueError(f'Expected pinned Ferrandi Ramulator {API_VERSION} receipt: {path}')
        if evidence.get('library_sha256') != fingerprint:
            raise ValueError(f'Ramulator {API_VERSION} library differs from its receipt: {library}')
        receipt_identity = str(path)
    else:
        evidence = selected.get('verified_installs', {}).get(fingerprint)
        if evidence is None:
            raise ValueError(f'Unverified Ramulator {API_VERSION} library: {library}; '
                             'supply FPGA_RAMULATOR_RECEIPT or use the pinned build launcher')
        receipt_identity = 'repository toolchain manifest'
    build = evidence.get('build_evidence')
    if not build or 'REPLACE' in str(build):
        raise ValueError(f'Missing verified Ramulator {API_VERSION} build evidence')

    # The Linux 2.1 library declares this SONAME. Check what the loader will open,
    # which can differ from the unversioned file used by the linker.
    runtime = library.with_name('libramulator.so.2')
    if not runtime.is_file() or not (library.samefile(runtime) or file_digest(runtime) == fingerprint):
        raise ValueError(f'Ramulator {API_VERSION} loader alias differs or is missing: {runtime}')
    return library, dict(repository=selected['repository'], revision=selected['revision'],
                         version=API_VERSION, library_sha256=fingerprint,
                         build_evidence=build, receipt=receipt_identity)


def runtime_env(env, library):
    libdir = str(library.parent)
    inherited = env.get('LD_LIBRARY_PATH')
    return dict(env, RAMULATOR2_LIBDIR=libdir,
                LD_LIBRARY_PATH=libdir + (os.pathsep + inherited if inherited else ''))


def main():
    parser = argparse.ArgumentParser(description=verify_install.__doc__)
    parser.add_argument('--prefix', type=Path, default=os.environ.get('RAMULATOR2_DIR'))
    parser.add_argument('--libdir', type=Path, default=os.environ.get('RAMULATOR2_LIBDIR'))
    parser.add_argument('--receipt', type=Path, help='Override the installed or registered receipt')
    parser.add_argument('--mdpi-prefix', type=Path, help='Also verify the installed Bambu MDPI driver')
    args = parser.parse_args()
    if args.prefix is None:
        parser.error('Set RAMULATOR2_DIR or pass --prefix')
    try:
        library, _ = verify_install(args.prefix, args.libdir, args.receipt)
        if args.mdpi_prefix:
            require_mdpi_driver(args.mdpi_prefix)
    except (OSError, ValueError) as exc:
        parser.exit(2, f'ERROR: {exc}\n')
    print(library)


if __name__ == '__main__':
    main()
