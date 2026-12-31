"""Fedora Remix: its base recipe, root, release manifest and audit, from a fake base. No builds."""
import importlib.util
import inspect
import io
import json
from pathlib import Path
import shutil
import struct
import tarfile
import tempfile
import tomllib
import unittest
from unittest.mock import patch

from orchard.image.publish import publish
from orchard.manifests import validate

PROJECT = Path(__file__).resolve().parents[1]


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, PROJECT / path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


fedora = load('fedora_build', 'build.py')
audit = load('fedora_audit', 'audit.py')
base = load('fedora_base', 'build_base.py')
entry = load('fedora_entry', 'tools/build.py')
ROOT_MAP = {'format': 1, 'block_size': 4096, 'blocks': 219_727, 'restored_bytes': 300_000_000, 'ranges': []}
LOCK = ''.join(f'{name} 0:1.0-1.fc45 aarch64\n' for name in audit.PACKAGES) + \
    f'gpg-pubkey 0:{audit.KEY_FINGERPRINT}-693e3a1d (none)\n'
WANTS = 'etc/systemd/system/'
KEY = (PROJECT / 'keys/orchardlinux-packages-rpm.asc').read_bytes()


def fake_base(path, lock=LOCK):
    """A Fedora base as build_base.py leaves it, with what the audit looks at."""
    files = {
        'usr/lib/os-release': b'NAME="Generic"\nVERSION_ID=45\n',
        'usr/share/dnf5/repos.d/fedora.repo': b'[fedora]\n', 'usr/share/dnf5/repos.d/fedora-updates.repo': b'[updates]\n',
        'usr/bin/rpm': b'\x7fELF\x02\x01\x01' + bytes(11) + b'\xb7\x00', 'usr/lib/sysimage/rpm/rpmdb.sqlite': b'db',
        'etc/fedora-packages.lock': lock.encode(),
        'etc/selinux/config': b'SELINUX=enforcing\nSELINUXTYPE=targeted\n', 'etc/selinux/targeted/policy': b'',
        'etc/shadow': b'root:!locked::0:99999:7:::\ntablet:!!:20000:0:99999:7:::\n',
        'etc/passwd': b'root:x:0:0:root:/root:/bin/bash\nnobody:x:65534:65534::/:/sbin/nologin\n'
                      b'tablet:x:1000:1000::/home/tablet:/bin/bash\n',
        'etc/group': b'root:x:0:\nwheel:x:10:tablet\ntablet:x:1000:\n', 'etc/machine-id': b'',
        'etc/sudoers': b'root\tALL=(ALL)\tALL\n\n%wheel\tALL=(ALL)\tALL\n',
        'etc/hostname': b'builder\n',
        **{name: b'#!/bin/sh\n' for name in ('usr/bin/resize2fs', 'usr/bin/fsck.vfat', 'usr/bin/chpasswd',
                                             'usr/bin/openssl', 'usr/bin/python3', 'usr/bin/sshd',
                                             'usr/libexec/iwd', 'usr/bin/restorecon', 'usr/bin/loginctl',
                                             'usr/libexec/bluetooth/bluetoothd', 'usr/bin/bluetoothctl')},
        **{'usr/bin/' + name: b'#!/bin/sh\n' for name in audit.BOOT_ENTRIES_COMMANDS if name != 'rpm'},
    }
    links = {'lib': 'usr/lib', 'bin': 'usr/bin', 'sbin': 'usr/sbin', 'usr/sbin': 'bin',
             'usr/bin/init': '../lib/systemd/systemd',
             'usr/lib/ld-linux-aarch64.so.1': 'ld-linux-aarch64.so.1.real',
             'etc/resolv.conf': '../run/systemd/resolve/stub-resolv.conf', 'etc/os-release': '../usr/lib/os-release',
             WANTS + 'getty.target.wants/serial-getty@ttyGS0.service': '/usr/lib/systemd/system/serial-getty@.service',
             **{WANTS + 'multi-user.target.wants/' + unit: '/usr/lib/systemd/system/' + unit
                for unit in ('sshd.service', 'systemd-networkd.service', 'iwd.service')},
             WANTS + 'sysinit.target.wants/systemd-resolved.service': '/usr/lib/systemd/system/systemd-resolved.service',
             WANTS + 'bluetooth.target.wants/bluetooth.service': '/usr/lib/systemd/system/bluetooth.service'}
    with tarfile.open(path, 'w:gz') as archive:
        def add(name, kind=tarfile.DIRTYPE, data=b'', link='', mode=0o755):
            member = tarfile.TarInfo(name)
            member.type, member.mode, member.size, member.linkname = kind, mode, len(data), link
            if name.startswith('home/tablet'):
                member.uid = member.gid = 1000
            archive.addfile(member, io.BytesIO(data) if kind == tarfile.REGTYPE else None)
        for directory in ('.', 'etc', 'etc/yum.repos.d', 'etc/selinux', 'etc/selinux/targeted', 'usr', 'usr/bin',
                          'usr/lib', 'usr/libexec', 'usr/lib/systemd', 'usr/lib/sysimage',
                          'usr/lib/sysimage/rpm', 'usr/share', 'usr/share/dnf5', 'usr/share/dnf5/repos.d', 'etc/systemd', 'etc/systemd/system', WANTS + 'getty.target.wants',
                          WANTS + 'sysinit.target.wants',
                          WANTS + 'multi-user.target.wants', 'dev', 'proc', 'run', 'home', 'home/tablet', 'root',
                          'var', 'var/lib'):
            add(directory)
        add('dev/null', tarfile.CHRTYPE)  # dropped: /dev arrives at boot
        for name, data in files.items():
            add(name, tarfile.REGTYPE, data, mode=0o000 if name == 'etc/shadow' else 0o644)
        for name, target in links.items():
            add(name, tarfile.SYMTYPE, link=target)
    receipt = path.with_name(path.name + '.json')
    receipt.write_text(json.dumps({'bytes': path.stat().st_size, 'sha256': fedora.sha(path), 'architecture': 'aarch64',
                                   'system': 'fedora'}))
    return receipt


def fake_artwork(directory):
    """What boot/build-artwork.py makes: a 2x2 splash and a logo of m1n1's size."""
    directory.mkdir()
    (directory / 'splash').write_bytes(b'OSPL' + (2).to_bytes(4, 'little') * 2 + bytes(16))
    (directory / 'logo.bin').write_bytes(audit.LOGO_MAGIC + bytes(audit.LOGO_BYTES - 16))
    return directory


def release(output, version='0.1.0', lock=LOCK):
    """The release build.py writes, with a fake block image in place of orchard's."""
    receipt = fake_base(output / 'base.tar.gz', lock)
    artwork = fake_artwork(output / 'artwork')
    release = output / 'release'
    release.mkdir()
    record = fedora.root_archive(output / 'base.tar.gz', receipt, artwork, release, version)
    shutil.copyfile(artwork / 'logo.bin', release / 'logo.bin')
    (release / 'root.blocks.zst').write_bytes(b'blocks')
    (release / 'root.map.json').write_text(json.dumps(ROOT_MAP))
    root = {**fedora.receipt(release / 'root.blocks.zst'), 'compression': 'zstd', 'format': 'blocks',
            'expanded_bytes': 100, 'members': 3, 'map': fedora.receipt(release / 'root.map.json')}
    return release, record, fedora.manifests(release, version, root)


def rewrite(output, keep, change=lambda member, data: data):
    """Rewrite the release's root with only the members KEEP accepts, their contents passed through
    CHANGE, and its record to match."""
    path = output / 'rootfs.tar.gz'
    with tarfile.open(path) as archive:
        members = [(m, archive.extractfile(m).read() if m.isfile() else None) for m in archive if keep(m)]
    members = [(m, change(m, data) if data is not None else None) for m, data in members]
    for member, data in members:
        if data is not None:
            member.size = len(data)
    with tarfile.open(path, 'w:gz') as archive:
        for member, data in members:
            archive.addfile(member, io.BytesIO(data) if data is not None else None)
    record = json.loads((output / 'rootfs.json').read_text())
    record.update(bytes=path.stat().st_size, sha256=fedora.sha(path), members=len(members),
                  expanded_bytes=sum(m.size for m, _ in members))
    (output / 'rootfs.json').write_text(json.dumps(record))


def validate_rpm(case, document):
    """orchard's schema, once it knows base = "rpm" (orchard's Fedora install support)."""
    schema = json.loads((Path(validate.__code__.co_filename).parents[2] / 'schemas/v2/install.schema.json').read_text())
    if 'rpm' not in schema['properties']['install']['properties']['base']['enum']:
        case.skipTest('this orchard\'s schema has no install.base "rpm" yet')
    validate(document)


# newuidmap's capability as shadow's package sets it (cap_setuid=ep): vfs_cap_data, revision 2.
SETUID_CAPABILITY = struct.pack('<5I', 0x02000001, 1 << 7, 0, 0, 0)
CAPABILITY = 'SCHILY.xattr.security.capability'


def with_capability(base_path, receipt, long_name):
    """The base as build_base.py's POSIX tar leaves it: newuidmap's capability in a pax record, and a
    long path named by a pax record as GNU tar writes it (./ first)."""
    with tarfile.open(base_path) as archive:
        members = [(m, archive.extractfile(m).read() if m.isfile() else None) for m in archive]
    with tarfile.open(base_path, 'w:gz', format=tarfile.PAX_FORMAT) as archive:
        for member, data in members:
            archive.addfile(member, io.BytesIO(data) if data is not None else None)
        for name, caps in (('usr/bin/newuidmap', SETUID_CAPABILITY), ('./' + long_name, None)):
            member = tarfile.TarInfo(name)
            member.size, member.mode = 3, 0o755
            if caps:
                member.pax_headers = {CAPABILITY: caps.decode('utf-8', 'surrogateescape')}
            archive.addfile(member, io.BytesIO(b'elf'))
    record = json.loads(receipt.read_text())
    record.update(bytes=base_path.stat().st_size, sha256=fedora.sha(base_path))
    receipt.write_text(json.dumps(record))


class FedoraRelease(unittest.TestCase):
    def test_file_capabilities_reach_the_root(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory)
            base_path = output / 'base.tar.gz'
            receipt = fake_base(base_path)
            long_name = 'usr/share/' + 'x' * 120
            with_capability(base_path, receipt, long_name)
            release = output / 'release'
            release.mkdir()
            fedora.root_archive(base_path, receipt, fake_artwork(output / 'artwork'), release, '0.1.0')
            with tarfile.open(release / 'rootfs.tar.gz') as archive:
                caps = archive.getmember('usr/bin/newuidmap').pax_headers[CAPABILITY]
                self.assertEqual(caps.encode('utf-8', 'surrogateescape'), SETUID_CAPABILITY)
                # The long path under its normalized name, not the base's ./ one.
                self.assertIn(long_name, archive.getnames())
                self.assertNotIn('./' + long_name, archive.getnames())

    def test_the_root_is_fedora_with_ssh_serial_wifi_and_the_orchard_repository(self):
        with tempfile.TemporaryDirectory() as directory:
            output, record, _ = release(Path(directory))
            with tarfile.open(output / 'rootfs.tar.gz') as archive:
                names = archive.getnames()
                read = lambda name: archive.extractfile(name).read()
                self.assertEqual(read('etc/yum.repos.d/orchard.repo').decode(),
                                 '[orchard]\nname=Orchard packages\n'
                                 'baseurl=https://github.com/OrchardLinux/packages/releases/download/fedora-aarch64/\n'
                                 'gpgcheck=1\nrepo_gpgcheck=0\n'
                                 'gpgkey=file:///etc/pki/rpm-gpg/RPM-GPG-KEY-orchardlinux\n')
                self.assertEqual(read('etc/pki/rpm-gpg/RPM-GPG-KEY-orchardlinux'), KEY)
                self.assertEqual(read('etc/hostname'), b'orchard-fedora\n')
                for unit in ('orchard-ready.service', 'orchard-selinux-relabel.service'):
                    self.assertEqual(archive.getmember(WANTS + 'multi-user.target.wants/' + unit).linkname,
                                     '/usr/lib/systemd/system/' + unit)
                self.assertEqual(read('usr/libexec/orchard-console'),
                                 (PROJECT / 'overlay/usr/libexec/orchard-console').read_bytes())
                self.assertTrue(archive.getmember('usr/libexec/orchard-ready').mode & 0o111)
                self.assertIn(b'sshd.service', read('usr/libexec/orchard-ready'))
                # Permissive only until the first relabel, which Fedora's mark asks for, without
                # the restart of Fedora's own relabel.
                self.assertIn(b'SELINUX=permissive\n', read('etc/selinux/config'))
                self.assertEqual(read('.autorelabel'), b'')
                self.assertEqual(archive.getmember(
                    'etc/systemd/system-generators/selinux-autorelabel-generator.sh').linkname, '/dev/null')
                self.assertEqual(archive.getmember('etc/resolv.conf').linkname,
                                 '../run/systemd/resolve/stub-resolv.conf')
                # m1n1 paints it when the system starts.
                self.assertTrue(read('usr/share/orchard/splash').startswith(b'OSPL'))
            self.assertNotIn('dev/null', names)
            self.assertEqual(audit.audit(output)['system'], 'fedora')

    def test_the_audit_refuses_a_root_without_the_serial_console(self):
        with tempfile.TemporaryDirectory() as directory:
            output, _, _ = release(Path(directory))
            rewrite(output, lambda m: 'serial-getty' not in m.name)
            with self.assertRaises(KeyError):
                audit.audit(output)

    def test_the_audit_refuses_a_root_without_loginctl_for_the_buttons_lock(self):
        with tempfile.TemporaryDirectory() as directory:
            output, _, _ = release(Path(directory))
            rewrite(output, lambda m: m.name != 'usr/bin/loginctl')
            with self.assertRaises(AssertionError):
                audit.audit(output)

    def test_the_audit_refuses_a_usb_network_that_stores_its_dhcp_lease(self):
        with tempfile.TemporaryDirectory() as directory:
            output, _, _ = release(Path(directory))
            usb = 'usr/lib/systemd/network/50-orchard-usb.network'
            rewrite(output, lambda m: True,
                    lambda m, data: data.replace(b'PersistLeases=no\n', b'') if m.name == usb else data)
            with self.assertRaises(AssertionError):
                audit.audit(output)

    def test_the_audit_refuses_a_root_without_wifi(self):
        with tempfile.TemporaryDirectory() as directory:
            output, _, _ = release(Path(directory))
            rewrite(output, lambda m: m.name != WANTS + 'multi-user.target.wants/iwd.service')
            with self.assertRaises(KeyError):
                audit.audit(output)

    def test_the_audit_refuses_a_root_without_the_selinux_relabel(self):
        with tempfile.TemporaryDirectory() as directory:
            output, _, _ = release(Path(directory))
            rewrite(output, lambda m: m.name != '.autorelabel')
            with self.assertRaises(KeyError):
                audit.audit(output)

    def test_the_audit_refuses_fedora_branding_and_a_kernel(self):
        for package in ('fedora-release-common', 'fedora-logos', 'kernel-core'):
            with self.subTest(package=package), tempfile.TemporaryDirectory() as directory:
                output, _, _ = release(Path(directory), lock=LOCK + package + ' 0:45-1 noarch\n')
                with self.assertRaises(AssertionError):
                    audit.audit(output)

    def test_the_audit_refuses_a_root_that_does_not_trust_orchards_key(self):
        with tempfile.TemporaryDirectory() as directory:
            output, _, _ = release(Path(directory), lock=LOCK.replace(audit.KEY_FINGERPRINT, '0' * 40))
            with self.assertRaises(AssertionError):
                audit.audit(output)

    def test_the_manifest_installs_with_rpm_and_the_account(self):
        with tempfile.TemporaryDirectory() as directory:
            output, _, path = release(Path(directory))
            manifest = tomllib.loads(path.read_text())
            self.assertEqual((manifest['distro'], manifest['name'], manifest['architecture']),
                             ('fedora', 'Fedora Remix', 'aarch64'))
            self.assertEqual(manifest['install'], {
                'default_root': '/fedora', 'base': 'rpm', 'ready': '/run/orchard-ready',
                'minimum_bytes': 1_500_000_000, 'recommended_bytes': 4_000_000_000,
                'account': {'user': 'tablet', 'password': True, 'pin': False, 'passwordless_sudo': False}})
            # The Fedora Remix logo m1n1 shows while it installs.
            self.assertEqual(manifest['logo'], fedora.receipt(output / 'logo.bin'))
            self.assertFalse(audit.ORCHARDS & manifest.keys())
            validate_rpm(self, manifest)
            if 'repository' not in inspect.signature(publish).parameters:
                self.skipTest("this orchard's publish has no --repository yet")
            try:
                hosted = tomllib.loads(publish(output, 'v0.1.0', Path(directory) / 'hosted', distro='fedora',
                                               repository='OrchardLinux/fedora').read_text())
            except (ValueError, KeyError) as error:
                self.skipTest(f"this orchard's publish does not take --distro fedora yet: {error}")
            self.assertEqual(hosted['distro'], 'fedora')
            self.assertEqual(hosted['release']['url'],
                             'https://github.com/OrchardLinux/fedora/releases/download/v0.1.0/release.toml')

    def test_the_audit_refuses_a_release_without_the_logo(self):
        with tempfile.TemporaryDirectory() as directory:
            output, _, _ = release(Path(directory))
            (output / 'logo.bin').write_bytes(b'not a logo')
            with self.assertRaises(AssertionError):
                audit.audit(output)


class FedoraBase(unittest.TestCase):
    def test_the_base_export_keeps_file_capabilities_and_no_other_attribute(self):
        self.assertEqual(base.EXPORT[-2:], ['--xattrs', '--xattrs-include=security.capability'])
        self.assertIn('--format=posix', base.EXPORT)
        source = (PROJECT / 'build_base.py').read_text()
        # The native export and the one inside the container alike.
        self.assertIn("command = [*EXPORT, '-C', str(root), '-cf', '-', '.']", source)
        self.assertIn("f'\\n{shlex.join(EXPORT)} -C {ROOT} -cf - . >&3\\n'", source)
        self.assertEqual(source.count("'tar', '--numeric-owner', '--one-file-system'"), 1)

    def test_the_recipe_installs_fedora_45_with_dnf_and_no_kernel(self):
        recipe = (PROJECT / 'base/install-base').read_text()
        self.assertIn('release=45', recipe)
        self.assertIn('--installroot="$root" --releasever="$release" --use-host-config', recipe)
        self.assertIn('--repo=fedora --repo=updates', recipe)
        # /proc is mounted fresh, never bind-mounted from the host (the shared Podman machine).
        self.assertIn('mount -t proc -o nosuid,nodev,noexec proc "$root/proc"', recipe)
        self.assertNotIn('rbind', recipe)
        # Only single node files are ever bound, never a directory of the outside.
        for line in recipe.splitlines():
            if '--bind' in line:
                self.assertEqual(line.strip(), 'mount --bind "/dev/$name" "$root/dev/$name"')
        install = recipe[recipe.index('  install \\'):recipe.index('chroot "$root" useradd')]
        for package in ('generic-release', 'iwd', 'bluez', 'openssh-server', 'systemd-networkd', 'selinux-policy-targeted',
                        'rpm', 'dnf5'):
            self.assertIn(' ' + package + ' ', install + ' ')
        for package in ('kernel', 'fedora-release', 'fedora-logos', 'linux-firmware', 'dracut'):
            self.assertNotIn(' ' + package, install.replace('--exclude', ''))
        self.assertIn("--exclude='fedora-release*' --exclude='fedora-logos*' --exclude='kernel*'", recipe)
        self.assertIn('rm -f "$root"/etc/ssh/ssh_host_*', recipe)

    def test_the_recipe_gets_orchards_key_and_imports_it_into_the_root(self):
        script = base.recipe()
        self.assertTrue(script.startswith('ORCHARD_KEY=/tmp/orchardlinux-packages-rpm.asc\n'))
        self.assertIn(KEY.decode(), script)
        self.assertIn('rpmkeys --root="$root" --import "$ORCHARD_KEY"', script)
        self.assertIn('keys/orchardlinux-packages-rpm.asc', entry.INPUTS['base'])

    def test_the_image_is_fedoras_official_one_pinned_by_digest(self):
        self.assertTrue(base.pinned(PROJECT / 'base').startswith('docker.io/library/fedora@sha256:'))

    def test_native_fedora_base_runs_the_recipe_and_returns_its_root(self):
        with tempfile.TemporaryDirectory() as directory:
            work = Path(directory)
            commands = []
            def run(command, **kwargs):
                commands.append(command)
                if command[0] == 'umoci':
                    (work / 'bundle/rootfs/etc').mkdir(parents=True)
            with patch.object(base.os, 'geteuid', return_value=0), \
                 patch.object(base.platform, 'system', return_value='Linux'), \
                 patch.object(base.platform, 'machine', return_value='aarch64'), \
                 patch.object(base.shutil, 'which', return_value='/tool'), \
                 patch.object(base.os, 'mknod', side_effect=lambda path, *_: Path(path).touch(), create=True), \
                 patch.object(base.subprocess, 'run', side_effect=run):
                root, image = base.native_root(work)
            self.assertEqual(root, work / 'bundle/rootfs/fedroot')
            self.assertTrue(image.startswith('docker.io/library/fedora@sha256:'))
            self.assertIn('dnf --assumeyes --installroot', commands[5][-1])


class SixtyFourBitOnly(unittest.TestCase):
    """Fedora has no 32-bit ARM version (Fedora 37 ended it): aarch64 only, and never silently."""

    def test_only_aarch64_is_built(self):
        self.assertEqual(sorted(base.ARCHITECTURES), ['aarch64'])
        self.assertEqual(entry.ARCHITECTURES, ('aarch64',))
        self.assertEqual(fedora.ARCHITECTURES, ('aarch64',))

    def test_the_reason_is_written_down(self):
        reason = 'Fedora has no 32-bit ARM version (Fedora 37 ended it)'
        self.assertIn(reason, entry.UNAVAILABLE)
        self.assertIn('64-bit devices only: ' + reason, (PROJECT / 'README.md').read_text())


if __name__ == '__main__':
    unittest.main()
