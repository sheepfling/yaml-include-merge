# Releasing

The [release workflow](../.github/workflows/release.yml) publishes `yaml-compose` to
PyPI when a stable GitHub Release is published. Merging a PR or pushing a tag alone
runs CI without uploading distributions.

## Validate the candidate

Check [PyPI release history](https://pypi.org/project/yaml-compose/#history) and Git tags
before choosing the next version. GitHub Releases can lag behind PyPI. For example,
`0.1.1` shipped on PyPI on 2026-10-28. Publishing a GitHub release to fill a historical
gap can trigger another upload of an existing version.

During development, keep the target version marked unreleased in the
[changelog](../CHANGELOG.md). In the finalization PR, set the planned release date
in UTC and check the installation instructions. If publication slips, update the date
and rerun checks. Use a clean checkout with full tag history.

```shell
git rev-parse HEAD
git describe --tags
```

Install the development dependencies and run all checks on that commit:

```shell
python -m pip install -e ".[dev]"
python -m scripts.ci
```

## Publish through GitHub

1. Merge the finalization PR. Confirm the supported-Python CI matrix passed on the
   exact commit on `main` you intend to tag, including any final documentation edits.
2. Verify the [PyPI project publisher](https://pypi.org/manage/project/yaml-compose/settings/publishing/)
   matches owner `sheepfling`, repository `yaml-include-merge`, workflow `release.yml`
   and environment `pypi`. See [Trusted Publishers](https://docs.pypi.org/trusted-publishers/adding-a-publisher/).
3. After approval, create and push the annotated `vX.Y.Z` tag on that commit.
   `setuptools-scm` derives the distribution version from the tag.
4. Publish a stable GitHub Release for that tag. The workflow reruns CI, builds both
   distributions, checks them with Twine, smoke-tests the wheel and uploads to PyPI.
5. Check the publish job and both files on PyPI. Install the exact version in a fresh
   environment with `python -m pip install "yaml-compose==X.Y.Z"` and run `python -m pip check`.

## Build the tagged version locally

Check out the tag and reinstall the project so its installed metadata reflects that
checkout. Set `RELEASE_TAG` to the tag being released, then run:

```shell
python -m pip install -e ".[dev]"
python -m scripts.release build
```

For PowerShell, set the variable with `$env:RELEASE_TAG = "vX.Y.Z"`; for a POSIX shell,
use `export RELEASE_TAG=vX.Y.Z`.

The helper checks that the tag matches the installed version, replaces prior wheel and
source-archive files in `dist/`, builds a fresh pair, and runs strict Twine validation.
It passes that resolved version to the build backend, as mdrepo does. Use `--output`
to select a different distribution directory.

For an approved manual release, confirm the version is absent from PyPI and no
automated upload is active. Upload only the validated pair from a clean output directory
with `python -m twine upload dist/*.whl dist/*.tar.gz`.
