"""Failure gates use actual Git/disk state; HTTP identities are controlled per case."""

import argparse
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch
import uuid

from coverage_android.identity import freeze_repository, verify_repository, durable_json, durable_copy
from coverage_android.__main__ import prepare, register
from coverage_android.transport import PackagingClient


class PackagingGatesTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name).resolve()
        self.repo = self.root / "repo"
        self.repo.mkdir()
        self.git("init", "-q")
        (self.repo / "Source.java").write_text("class Source {}\n")
        self.git("add", ".")
        self.git("-c", "user.name=Fixture", "-c", "user.email=fixture@example.test", "commit", "-qm", "fixture")

    def git(self, *args):
        return subprocess.run(["git", "-C", str(self.repo), *args], check=True, capture_output=True).stdout

    def test_checkout_and_head_changes_are_rejected(self):
        snapshot = freeze_repository(self.repo)
        verify_repository(snapshot)
        (self.repo / "Source.java").write_text("class Other {}\n")
        with self.assertRaises(ValueError):
            verify_repository(snapshot)

    def test_assume_unchanged_cannot_hide_stale_classes(self):
        self.git("update-index", "--assume-unchanged", "Source.java")
        (self.repo / "Source.java").write_text("class Wrong {}\n")
        self.assertEqual(b"", self.git("status", "--porcelain"))
        with self.assertRaises(ValueError):
            freeze_repository(self.repo)

    def test_untracked_source_is_not_silently_ignored(self):
        (self.repo / "Other.kt").write_text("class Other")
        with self.assertRaises(ValueError):
            freeze_repository(self.repo)

    def test_symlink_is_frozen_without_following_target(self):
        (self.repo / "link").symlink_to("Source.java")
        self.git("add", "link")
        self.git("-c", "user.name=Fixture", "-c", "user.email=fixture@example.test", "commit", "-qm", "link")
        snapshot = freeze_repository(self.repo)
        self.assertTrue(snapshot["files"]["link"].startswith("symlink:"))
        (self.repo / "link").unlink()
        (self.repo / "link").symlink_to("/tmp")
        with self.assertRaises(ValueError):
            verify_repository(snapshot)

    def test_context_is_private_and_not_reusable(self):
        path = self.root / "private.json"
        durable_json(path, {"secret": "fixture"})
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        self.assertEqual(json.loads(path.read_bytes()), {"secret": "fixture"})

    def test_artifact_exact_recovery_and_conflict_are_immutable(self):
        source = self.root / 'source'
        source.write_bytes(b'original')
        target = self.root / 'artifact'
        durable_copy(source,target)
        durable_copy(source,target)
        self.assertEqual(target.read_bytes(),b'original')
        source.write_bytes(b'changed')
        with self.assertRaises(ValueError):
            durable_copy(source,target)
        self.assertEqual(target.read_bytes(),b'original')

    def test_prepare_requires_separate_credentials_and_exact_cycle_head(self):
        config = dict(repository=str(self.repo), server_url="http://localhost:1", cycle_id=str(uuid.uuid4()),
            target_ref="HEAD", app_project=":app", variant="primaryDebug", application_id="coverage.fixture",
            version_name="1", version_code=1, toolchain=dict(agp="8.10.1",gradle="8.13",kotlin="1.8.10",jdk="21"))
        config_path = self.root / "config.json"
        config_path.write_text(json.dumps(config))
        args = argparse.Namespace(config=config_path, work=self.root / "work")
        with patch.dict(os.environ, COVERAGE_PACKAGING_TOKEN="same", COVERAGE_RUN_UPLOAD_TOKEN="same"):
            with self.assertRaises(ValueError):
                prepare(args)
        with patch.dict(os.environ, COVERAGE_PACKAGING_TOKEN="packaging", COVERAGE_RUN_UPLOAD_TOKEN="run"), patch("coverage_android.__main__.client") as factory:
            transport = factory.return_value
            transport.request.side_effect = [dict(platforms=dict(android=dict(registration=True,build_schema=2))),
                                              dict(cycle=dict(head_sha="0"*40,status="active"))]
            with self.assertRaises(ValueError):
                prepare(args)
            self.assertFalse(args.work.exists())
            transport.request.side_effect = [dict(platforms=dict(android=dict(registration=True,build_schema=2))),
                dict(cycle=dict(head_sha=self.git("rev-parse","HEAD").decode().strip(),status="active"))]
            prepare(args)
            self.assertNotIn(b"packaging", (args.work / "context.json").read_bytes())
            with self.assertRaises(FileExistsError):
                args.work.mkdir(exist_ok=False)

    def test_endpoint_cannot_redirect_credentials_via_url_fields(self):
        for url in ("http://user:password@host", "https://host/path", "https://host?token=x", "file:///tmp/test"):
            with self.assertRaises(ValueError):
                PackagingClient(url, "fixture")

    def test_prepare_accepts_unflavored_debug_and_keeps_release_rejected(self):
        """Exercise prepare's real gate without network or prebuilt SDK dependencies."""
        sdk = self.root/'sdk'
        for relative,raw in [('helper/engine-profile.json',b'{}'),
                ('runtime/build/outputs/aar/coverage-runtime-debug.aar',b'fixture-runtime'),
                ('gradle/coverage.init.gradle',b'fixture-plugin')]:
            path = sdk/relative
            path.parent.mkdir(parents=True,exist_ok=True)
            path.write_bytes(raw)
        config = dict(repository=str(self.repo),server_url='http://localhost:1',cycle_id=str(uuid.uuid4()),
            target_ref='HEAD',app_project=':app',variant='debug',application_id='coverage.fixture',
            version_name='1',version_code=1,toolchain=dict(agp='8.10.1',gradle='8.13',kotlin='1.8.10',jdk='21'))
        config_path = self.root/'config.json'
        for index,variant in enumerate(('debug','primaryDebug','release','primaryRelease','Debug','primarydebug','debug/../release')):
            with self.subTest(variant=variant), patch('coverage_android.__main__.SDK',sdk), patch.dict(
                    os.environ,COVERAGE_PACKAGING_TOKEN='packaging',COVERAGE_RUN_UPLOAD_TOKEN='run'), patch(
                    'coverage_android.__main__.client') as factory:
                config['variant'] = variant
                config_path.write_text(json.dumps(config))
                args = argparse.Namespace(config=config_path,work=self.root/('variant-work-'+str(index)))
                transport = factory.return_value
                transport.request.side_effect = [dict(platforms=dict(android=dict(registration=True,build_schema=2))),
                    dict(cycle=dict(head_sha=self.git('rev-parse','HEAD').decode().strip(),status='active'))]
                if variant in ('debug','primaryDebug'):
                    prepare(args)
                    self.assertEqual(json.loads((args.work/'metadata.json').read_bytes())['variant'],variant)
                else:
                    with self.assertRaisesRegex(ValueError,'Debug variant'):
                        prepare(args)
                    factory.assert_not_called()
                    self.assertFalse(args.work.exists())

    def test_gradle_debug_guard_uses_public_build_type_without_name_suffix_gate(self):
        """Check the exported init script's selection contract without invoking Gradle."""
        plugin = Path(__file__).resolve().parents[2]/'gradle/coverage.init.gradle'
        source = plugin.read_text()
        self.assertIn("components.selector().withBuildType('debug')",source)
        self.assertIn("variant.buildType != 'debug'",source)
        self.assertNotIn("context.metadata.variant.endsWith('Debug')",source)

    def test_register_conflict_never_creates_distribution(self):
        work = self.root / "work"
        work.mkdir()
        context = dict(repository=freeze_repository(self.repo), metadata=dict(server_url="http://localhost:1"))
        durable_json(work / "context.json", context)
        durable_json(work / "manifest.json", dict(build_id=str(uuid.uuid4()),cycle_id=str(uuid.uuid4()),artifacts={}))
        args = argparse.Namespace(work=work, distribution=self.root / "distribution", apksigner=Path("/missing"))
        with patch("coverage_android.__main__.client") as factory:
            factory.return_value.register.return_value = dict(artifact_state="ready",build_id="wrong")
            with self.assertRaises(ValueError):
                register(args)
            self.assertFalse(args.distribution.exists())


if __name__ == "__main__":
    unittest.main()
