"""Build repeatable candidate wheels; update only the P1-B example's installed assets."""

import json
import shutil
import subprocess
import sys
import tarfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main():
    output = ROOT / "dist/p1b"
    report = ROOT / "reports/p1b"
    output.mkdir(parents=True, exist_ok=True)
    report.mkdir(parents=True, exist_ok=True)
    names = ["tasks", "files", "notify", "ai"]
    for name in ["core", *names]:
        source = ROOT if name == "core" else ROOT / "packages/modules" / name
        with (report / f"{name}-build.log").open("w") as log:
            subprocess.run([sys.executable, "-m", "build", "--wheel",
                            "--outdir", str(output), str(source)], check=True,
                           stdout=log, stderr=subprocess.STDOUT)
    app = ROOT / "examples/automation-studio"
    for name in names:
        package = ROOT / "packages/modules" / name / "src/cmstack_official" / name
        bundle = json.loads((package / "cmstack-module.json").read_text())
        # This new, not-yet-released app intentionally tracks official module source assets.
        # A later fresh CLI installation verifies distributability without these updates.
        for target, source in bundle["files"].items():
            shutil.copyfile(package / source, app / target)
        (app / f"modules/{name}.json").write_text(json.dumps(bundle["manifest"], indent=2) + "\n")
    wheels = sorted(output.glob("*.whl"))
    with tarfile.open(output / "candidate-wheels.tar.gz", "w:gz") as archive:
        for path in wheels:
            archive.add(path, arcname=path.name)
            shutil.copyfile(path, app / "vendor" / path.name)
    print(f"Built {len(wheels)} candidate wheels and refreshed P1-B example assets.")


if __name__ == "__main__":
    main()
