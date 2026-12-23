# CMStack 0.2.3 Developer Preview 1 release notes

CMStack 0.2.3 Developer Preview 1 is intended for local developer evaluation.
Current validation is primarily Windows-local. Linux full-application resource
certification, public deployment validation, and full production certification
are outside this release scope.

## Included

- Core 0.2.3 with SQLite and optional PostgreSQL support
- CMVue 0.2.10 and the typed SDK 0.1.0
- Ten independently installable official modules at 0.1.0
- P1-C Agent Toolkit context search, module generation, Change Guard and quality commands
- CMStudio development workbench with canvas, source location, reviewed SFC write-back, HMR, snapshots, version comparison and rollback
- Reference examples, tests, public documentation and third-party notices

## Release assets

The release bundle contains the public source archive, the byte-preserved
accepted RC7 install archive, `SHA256SUMS`, and this release-notes file. Verify
the published checksums before use.

The source archive was prepared from a fresh public Git baseline after release
hygiene review. It excludes three internal design-proposal CSS files.
Framework and application implementation files were compared with the accepted
RC7 source package and retain the same contents after line-ending
normalization. Documentation links and release-hygiene tooling were updated
for this distribution. The source archive checksum is recorded in
`SHA256SUMS`.

The same commit and `v0.2.3-preview.1` tag are published on
[GitHub](https://github.com/CouMon/CMStack) and
[Gitee](https://gitee.com/CouMon/CMStack).

## Known limitations

- Validation is Windows-local for this Developer Preview.
- Linux, SSH, WSL, virtual machines and public deployment are outside scope.
- AI client authentication, paid model calls and owner visual approval are not
  required for this preview.
- CMStudio is a development-time tool and is removed from ordinary production
  builds.

## Licensing

CMStack-owned code is MIT unless a package declares otherwise. Third-party
components retain their own licenses and notices. See `LICENSE`,
`docs/DEPENDENCIES.md` and `packages/cmstack/src/cmstack/templates/THIRD_PARTY_NOTICES.txt`.
