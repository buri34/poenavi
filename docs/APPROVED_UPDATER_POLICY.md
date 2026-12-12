# Approved updater policy

`PoENaviUpdater.exe` is a small, version-independent bootstrapper. Normal PoENavi
releases reuse one reviewed updater binary instead of rebuilding it for every app
release. This keeps its byte identity stable while its update protocol remains
compatible.

## Release behavior

1. `scripts/approved_updater.json` pins the binary's source release and commit,
   archive SHA-256, updater SHA-256, and file version. It separately pins the
   reviewed current-source baseline used for future change detection.
2. `scripts/verify_approved_updater.py` fails the build if current updater source
   files no longer match that reviewed baseline. The baseline can differ from
   the older binary source; the archive and executable hashes remain the binary
   identity proof.
3. `scripts/prepare_approved_updater.ps1` downloads the pinned release archive,
   verifies the archive hash, extracts only `PoENaviUpdater.exe`, and verifies
   the executable hash.
4. Windows verification and release workflows pass that exact binary to
   `scripts/build_release.ps1`. Packaging verifies the hash again.

The updater therefore retains its approved `FileVersion` and `ProductVersion`.
The main `PoENavi.exe` version continues to match the current release tag.

## Approving a replacement updater

A replacement is required when the updater protocol or updater implementation
changes. It must not be promoted by changing only a hash in the manifest.

1. Build the candidate on the normal Windows CI runner.
2. Review the updater source diff and run updater/update-controller tests.
3. Verify the candidate archive and executable with malware scanners and a real
   Windows update from the previous supported release.
4. Publish the reviewed candidate as an immutable release asset.
5. Update every binary-provenance and tracked-source field in
   `scripts/approved_updater.json`, including both commits and the tracked
   source fingerprint.
6. Confirm the standard release workflows package the byte-identical approved
   executable.

If any provenance or hash check fails, the release must stop rather than rebuild
or silently substitute another updater.
