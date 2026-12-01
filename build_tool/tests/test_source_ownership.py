"""Replay retained compiler bytes through the real assembler without any build tools."""

import base64
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from coverage_android.bundle import assemble
from coverage_android.identity import digest, encoded
from ioscoverage.analysis.android.lines import normalize
from ioscoverage.storage.android_class import jacoco_class_id
from ioscoverage.analysis.mapping.jvm_source_non_executable import declared_package


class CompilerSourceOwnershipTests(unittest.TestCase):
    def setUp(self):
        """Only unrelated APK/Git gates are substituted; source binding and normalization run."""
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.repo = self.root/'repo'
        self.work = self.root/'work'
        self.repo.mkdir()
        self.work.mkdir()
        self.fixture = json.loads((Path(__file__).parent/'fixtures/kotlin_source_ownership.json').read_bytes())
        self.sources = {'src/actual/History.kt':self.fixture['sources']['History.kt'],
            'src/actual/Inline.kt':self.fixture['sources']['Inline.kt'],
            'src/fixture/History.kt':'package decoy\n'+ '// not compiled instructions\n'*60}

    def export(self):
        """Freeze actual fixture bytes and source membership, then invoke production assemble."""
        files = {}
        for relative,source in self.sources.items():
            path = self.repo/relative
            path.parent.mkdir(parents=True,exist_ok=True)
            path.write_text(source)
            files[relative] = digest(path.read_bytes())
        classes = {}
        probes = {}
        for name,data in self.fixture['classes'].items():
            raw = base64.b64decode(data)
            classes[name+'.class'] = digest(raw)
            probes[name] = (str(jacoco_class_id(raw)),1)
            for directory in (self.work/'classes',self.work/'compiler'):
                path = directory/(name+'.class')
                path.parent.mkdir(parents=True,exist_ok=True)
                path.write_bytes(raw)
        snapshot = dict(root=str(self.repo),commit='a'*40,files=files,children={})
        metadata = dict(build_id='fixture-build',variant='debug')
        apk = self.work/'app.apk'
        with ZipFile(apk,'w') as archive:
            archive.writestr('assets/coverage/build.json',encoded(metadata))
        export = dict(build_id=metadata['build_id'],variant='debug',toolchain={},plugins=[],components=[dict(project=':app')],
            modules=[dict(module_id=':app',directory=str(self.repo),build_directory=str(self.repo/'build'),
                namespace='fixture',variant='debug',kind='source')],generators=[],
            compilers=[dict(module_id=':app',git=snapshot,directory=str(self.work/'compiler'),
                class_sha256=classes,sources={str(self.repo/path):sha for path,sha in files.items()})],apk=str(apk))
        (self.work/'gradle-inputs.json').write_bytes(encoded(export))
        with patch('coverage_android.bundle.verify_repository'), patch('coverage_android.bundle.resolved_artifacts',return_value=({},[],{})), patch('coverage_android.bundle.validate_bundle'), patch('coverage_android.bundle.GitRepository'):
            _,artifacts = assemble(dict(repository=snapshot,metadata=metadata,toolchain={},app_project=':app'),self.work,probes)
        with ZipFile(artifacts['analysis_bundle']) as archive:
            return {name:archive.read(name) for name in archive.namelist()}

    def test_directory_match_cannot_override_actual_declared_package(self):
        """Both files are compiler inputs; only the package-correct file can own green lines."""
        bundle = self.export()
        classes = json.loads(bundle['class-index.json'])['classes']
        history = next(c for c in classes if c['name']=='fixture/History')
        self.assertEqual(history['source_path'],'src/actual/History.kt')
        rows = normalize(bundle,self.fixture['rows'],self.fixture['metadata'],{})
        green = [row for row in rows if row['state']=='covered']
        self.assertTrue(green)
        self.assertTrue(all(row['path'].startswith('src/actual/') for row in green))
        self.assertFalse(any(row['path']=='src/fixture/History.kt' for row in rows))

    def test_same_package_and_basename_are_ambiguous_even_with_one_directory_match(self):
        """A familiar directory cannot choose among two legitimate package candidates."""
        self.sources['src/fixture/History.kt'] = self.fixture['sources']['History.kt']
        with self.assertRaisesRegex(ValueError,'ambiguous compiler source'):
            self.export()

    def test_package_in_comments_or_raw_strings_cannot_supply_source_ownership(self):
        """Lexical trivia/payload cannot impersonate a declaration when the real source is absent."""
        del self.sources['src/actual/History.kt']
        self.sources['src/fixture/History.kt'] = '/*\npackage fixture\n*/\nval text = """\npackage fixture\n"""\n'
        with self.assertRaisesRegex(ValueError,'unresolved compiler SourceFile'):
            self.export()

    def test_package_reader_handles_default_packages_comments_and_java_multiline_headers(self):
        """Use the same lexical owner as production, including fail-closed unsupported syntax."""
        cases = [('A.kt','class A', ''),('A.java','class A {}',''),
            ('A.kt','/* package decoy */\npackage fixture /* comment */ . nested\nclass A','fixture.nested'),
            ('A.java','package\n fixture /* comment */ . nested; class A {}','fixture.nested'),
            ('A.kt','package `quoted`\nclass A',None),
            ('A.java',r'package f\u0069xture; class A {}','fixture'),
            ('A.kt','package first\npackage second\nclass A',None)]
        for path,source,expected in cases:
            with self.subTest(source=source):
                self.assertEqual(declared_package(path,source),expected)

    def test_java_unicode_in_body_does_not_disqualify_the_package_correct_source(self):
        """Retained Java class bytes still bind when a legal trailing comment uses Unicode escapes."""
        self.fixture = json.loads((Path(__file__).parent/'fixtures/java_source_ownership.json').read_bytes())
        self.sources = {'src/actual/History.java':self.fixture['source']+'\n// '+r'\u0041 \\u12G4'+'\n',
            'src/fixture/History.java':'package decoy;\n// same basename and directory, wrong package\n'}
        bundle = self.export()
        classes = json.loads(bundle['class-index.json'])['classes']
        history = next(c for c in classes if c['name']=='fixture/History')
        self.assertEqual(history['source_path'],'src/actual/History.java')
