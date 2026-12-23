# Releasing

Seekloft follows [Semantic Versioning 2.0.0](https://semver.org/) strictly, and
the changelog follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

## One version

The version lives in one place: `version` in `pyproject.toml`, always plain
`MAJOR.MINOR.PATCH` (no `.dev`, `-rc` or other suffix). Everything else follows it:

- the Python package and `seekloft.__version__`
- the API: the OpenAPI `info.version` and `/api/v1/health`
- the web app: `version` in `web/package.json` (kept equal; a test fails otherwise)
- the image: the `org.opencontainers.image.version` label and the GHCR tags
- the Android app: `versionName` (and `versionCode` = MAJOR·10000 + MINOR·100 +
  PATCH), read from `pyproject.toml` by `android/app/build.gradle.kts`

`tests/unit/test_version.py` checks that they agree and that the version is plain
SemVer. On `main` the version is the **next** release; it becomes a release only
when its tag is pushed.

## What counts as breaking

A new feature bumps MINOR and a fix bumps PATCH. A breaking change bumps MAJOR;
before 1.0.0 (where SemVer allows breaking changes in any release) it bumps MINOR
and is marked **BREAKING** in the changelog.

Breaking means an existing installation, client or connector stops working or
behaves differently without a change on its side:

| Contract | Breaking | Not breaking |
|---|---|---|
| REST API (`/api/v1`) | Removing or renaming a path, parameter or field; changing a type or meaning; renaming or reusing an error `code`; requiring a new parameter | New paths, optional parameters, new fields in answers, new error codes |
| Configuration | Removing or renaming a key in `seekloft.toml` or a `SEEKLOFT_*` variable; changing a default so that data or access change | New keys with safe defaults; deprecating a key that still works |
| Connector SDK | Changing the `Connector` protocol, the `Item` model or an SDK helper's signature so that an existing connector fails | New optional hooks and helpers |
| Data layout | A migration that can't run automatically, or that can't be undone by restoring the previous image and its data folders | Automatic, versioned migrations (`seekloft.migrations`) |
| Deployment | A new required service, port or volume in `compose.yaml` | New optional profiles |

A breaking change gets a deprecation period where possible (the old form keeps
working and logs a warning for at least one MINOR release) and always a
**migration note** in the changelog entry.

## Making a release

1. Make sure `main` is green and the `[Unreleased]` section of `CHANGELOG.md`
   describes everything since the last release.
2. In a release PR: set `version` in `pyproject.toml` and `web/package.json` to the
   new version, run `uv lock`, and rename `[Unreleased]` to
   `[X.Y.Z] - YYYY-MM-DD` with a fresh empty `[Unreleased]` above it. Refresh the
   screenshots if the UI changed (`cd web && npm run screenshots`).
3. After the merge, tag that commit and push the tag:
   `git tag -a vX.Y.Z -m "Seekloft X.Y.Z" && git push origin vX.Y.Z`.
4. The `release` workflow checks that the tag matches the version in
   `pyproject.toml`, builds the image for amd64 and arm64 and pushes it to
   `ghcr.io/<owner>/seekloft` as `X.Y.Z`, `X.Y`, `X` (from 1.0.0 on) and `latest`.
   It also builds the signed Android APK and attaches `seekloft-X.Y.Z.apk` and its
   `.sha256` to the GitHub release (created as a draft if it doesn't exist yet).
5. Write the GitHub release from the changelog entry and publish it.

## Android signing key

Every release APK is signed with the same key, or phones can't update the app
without uninstalling it (which signs them out and drops the offline copy). The key
belongs to the owner and never enters the repository. Create it once:

```sh
keytool -genkeypair -v -keystore seekloft-release.jks -alias seekloft \
  -keyalg RSA -keysize 4096 -validity 10000
```

Keep the `.jks` file and its passwords in a backup; a lost key means a new app
identity, and every phone has to uninstall and reinstall. Then add four repository
secrets (Settings → Secrets and variables → Actions):

| Secret | Value |
|---|---|
| `ANDROID_KEYSTORE_BASE64` | `base64 -w0 seekloft-release.jks` |
| `ANDROID_KEYSTORE_PASSWORD` | the keystore password |
| `ANDROID_KEY_ALIAS` | `seekloft` |
| `ANDROID_KEY_PASSWORD` | the key password |

Without them the `android` job of the release workflow fails; the image is
published anyway. CI on pull requests builds only unsigned debug APKs.

Tags are never moved or reused. A broken release is fixed by the next PATCH.
