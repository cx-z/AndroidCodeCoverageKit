"""Run the same history controls on real Kotlin 1.8.10 independently compiled classes."""
import argparse
import os
from pathlib import Path
import subprocess
import tempfile

from verify_history import run

SOURCE = """package fixture
object History {
    @JvmStatic fun login(): Int { return 101 } // login
    @JvmStatic fun other(): Int { return 202 } // other
    @JvmStatic fun fragment(): Int {
        val kept = 10 // kept
        val edited = 20 // edited
        return kept + edited // result
    }
    @JvmStatic fun partial(first: Boolean): Int { return if (first) 1 else 2 } // partial
    @JvmStatic fun exercise(hit: Boolean) { if (hit) { login(); fragment(); partial(true) } }
}
"""


def verify(java_home, cache):
    """Use existing exact-version compiler jars; no Gradle, Git or toolchain mutation."""
    coordinates = [
        ("org.jetbrains.kotlin", "kotlin-compiler-embeddable", "1.8.10"),
        ("org.jetbrains.kotlin", "kotlin-stdlib", "1.8.10"),
        ("org.jetbrains.kotlin", "kotlin-script-runtime", "1.8.10"),
        ("org.jetbrains.kotlin", "kotlin-reflect", "1.6.10"),
        ("org.jetbrains.kotlin", "kotlin-daemon-embeddable", "1.8.10"),
        ("org.jetbrains.intellij.deps", "trove4j", "1.0.20200330"),
        ("org.jetbrains", "annotations", "13.0"),
    ]
    jars = []
    for group, artifact, version in coordinates:
        found = list((cache / group / artifact / version).glob("*/" + artifact + "-" + version + ".jar"))
        assert len(found) == 1, (group, artifact, "missing/ambiguous cached compiler dependency")
        jars.append(found[0])
    classpath = os.pathsep.join(map(str, jars))

    def compile_source(source, destination):
        result = subprocess.run([str(java_home / "bin/java"), "-cp", classpath,
            "org.jetbrains.kotlin.cli.jvm.K2JVMCompiler", "-no-stdlib", "-no-reflect", "-jvm-target", "1.8",
            "-classpath", classpath, "-d", str(destination), str(source)], capture_output=True, text=True, timeout=60)
        if result.returncode:
            raise RuntimeError(result.stderr)

    versions = dict(A=SOURCE, B=SOURCE.replace("return 202", "return 303"),
        C=SOURCE.replace("val edited = 20", "val edited = 30"), D="// shifted\n" * 10 + SOURCE,
        Restore=SOURCE, Copy=SOURCE.replace("    @JvmStatic fun partial", "    @JvmStatic fun copy(): Int {\n        val kept = 10 // kept\n        return kept\n    }\n    @JvmStatic fun partial"),
        Control=SOURCE.replace("        val kept = 10", "        if (System.nanoTime() == 0L) return 0\n        val kept = 10"))
    run(java_home, Path(tempfile.mkdtemp(prefix="android-p0-kotlin-history-")), versions, compile_source, "History.kt")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("java_home", type=Path)
    parser.add_argument("--cache", type=Path, default=Path.home() / ".gradle/caches/modules-2/files-2.1")
    args = parser.parse_args()
    verify(args.java_home, args.cache)
