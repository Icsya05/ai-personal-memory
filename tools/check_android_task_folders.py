"""Compile Android sources and run the task folder fixtures on a local JVM."""
import argparse
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

from android_http_deps import dependencies


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("android-jar", "zxing", "json-jar", "http-deps"):
        parser.add_argument("--" + name, required=True, type=Path)
    parser.add_argument("--ecj", type=Path, help="Use ECJ instead of javac")
    args = parser.parse_args()
    jars, _, _ = dependencies(args.http_deps)
    root = Path(__file__).resolve().parents[1]
    android = root / "android"
    fixtures = ("TaskMaterialFolderCheck", "MaterialFileCheck", "TaskHandoffCheck")
    libraries = [args.zxing, *jars]
    compiler = (["java", "-jar", str(args.ecj), "-8"] if args.ecj
                else ["javac", "-source", "8", "-target", "8"])
    with TemporaryDirectory(prefix="shiyi-task-folder-jvm-") as work:
        compile_path = os.pathsep.join(map(str, [args.android_jar, *libraries]))
        subprocess.run([*compiler, "-encoding", "UTF-8", "-cp", compile_path, "-d", work,
                        *sorted(android.glob("src/**/*.java")),
                        *(android / (fixture + ".java") for fixture in fixtures)], check=True)
        runtime_path = os.pathsep.join(map(str, [args.json_jar, work, *libraries]))
        for fixture in fixtures:
            subprocess.run(["java", "-cp", runtime_path, "app.shiyi.memory." + fixture], check=True)


if __name__ == "__main__":
    main()
