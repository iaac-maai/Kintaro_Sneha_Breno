"""Assemble the static website (GitHub Pages) into _site/.

    python3 tools/build_site.py [out_dir]       (default _site)

The page detects that no Python service is running and loads the housegen package into the
browser (Pyodide, see web/model_worker.js), so the hosted site runs the same model code.

    _site/index.html, model_worker.js        web client
    _site/py/housegen/*.py, py/manifest.json the model, fetched by the worker
    _site/data/...                           dataset outlines, batch results, previews
"""
import json
import os
import shutil
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def main(out):
    out = os.path.abspath(out)
    if os.path.isdir(out):
        shutil.rmtree(out)
    os.makedirs(out)
    for f in ("index.html", "model_worker.js"):
        shutil.copy(os.path.join(ROOT, "web", f), out)
    py = os.path.join(out, "py", "housegen")
    os.makedirs(py)
    files = sorted(f for f in os.listdir(os.path.join(ROOT, "housegen"))
                   if f.endswith(".py") and f != "rhino_io.py")
    for f in files:
        shutil.copy(os.path.join(ROOT, "housegen", f), py)
    with open(os.path.join(out, "py", "manifest.json"), "w") as fh:
        json.dump(files, fh)
    shutil.copytree(os.path.join(ROOT, "data", "cvcfp"), os.path.join(out, "data"))
    open(os.path.join(out, ".nojekyll"), "w").close()
    n = sum(len(fs) for _, _, fs in os.walk(out))
    print("built %s (%d files)" % (out, n))


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else os.path.join(ROOT, "_site"))
