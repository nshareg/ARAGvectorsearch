"""Build the HNSW engine and its Java adapter with the installed JDK."""

import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
ENGINE = ROOT / "engine"
BUILD = ROOT / "build"
FLAGS = ["--add-modules", "jdk.incubator.vector", "-Xlint:all,-incubating", "-Werror"]


def java_tool(name):
    java_home = os.environ.get("JAVA_HOME")
    executable = name + ".exe" if sys.platform == "win32" else name
    candidate = Path(java_home) / "bin" / executable if java_home else shutil.which(name)
    if not candidate or not Path(candidate).is_file():
        raise RuntimeError(f"Java 25 is required: cannot find {name}. Set JAVA_HOME.")
    return str(candidate)


def source_hash(sources, root):
    digest = hashlib.sha256()
    for source in sources:
        digest.update(str(source.relative_to(root)).encode())
        digest.update(source.read_bytes())
    return digest.hexdigest()


def compile_jar(name, sources, classpath=None):
    classes = BUILD / name
    if classes.exists():
        shutil.rmtree(classes)
    classes.mkdir(parents=True)

    command = [java_tool("javac"), *FLAGS]
    if classpath is not None:
        command.extend(["-cp", str(classpath)])
    command.extend(["-d", str(classes), *map(str, sources)])
    subprocess.run(command, check=True)

    jar = BUILD / f"{name}.jar"
    subprocess.run([java_tool("jar"), "--create", "--file", str(jar),
                    "-C", str(classes), "."], check=True)
    return jar


def build():
    engine_sources = sorted((ENGINE / "src/main/java").rglob("*.java"))
    if not engine_sources:
        raise RuntimeError(f"No engine sources found in {ENGINE}")
    bridge_sources = sorted((ROOT / "java").rglob("*.java"))
    version = subprocess.check_output([java_tool("javac"), "-version"], text=True).strip()
    if not version.startswith("javac 25"):
        raise RuntimeError(f"Java 25 required; found {version}")

    identity = {
        "engine_path": str(ENGINE.relative_to(ROOT)),
        "engine_sha256": source_hash(engine_sources, ENGINE),
        "bridge_sha256": source_hash(bridge_sources, ROOT),
        "compiler": version,
        "compiler_flags": FLAGS,
    }
    manifest = BUILD / "identity.json"
    jars = (BUILD / "engine.jar", BUILD / "app.jar")
    if manifest.exists() and json.loads(manifest.read_text()) == identity:
        if all(jar.exists() for jar in jars):
            return identity

    # A failed compile must leave the build marked stale for the next launch.
    manifest.unlink(missing_ok=True)
    engine_jar = compile_jar("engine", engine_sources)
    compile_jar("app", bridge_sources, classpath=engine_jar)
    manifest.write_text(json.dumps(identity, indent=2) + "\n")
    return identity


if __name__ == "__main__":
    print(json.dumps(build(), indent=2))
