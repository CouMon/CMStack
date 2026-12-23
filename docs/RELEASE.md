# CMStack 0.2.3 Developer Preview 1

## Version

- Product version: CMStack 0.2.3 Developer Preview 1
- Git tag: `v0.2.3-preview.1`
- Core: 0.2.3
- CMVue: 0.2.10
- TypeScript SDK: 0.1.0
- Official modules: 0.1.0
- Agent Toolkit: P1-C
- CMStudio: integrated development workbench enabled during development

## Release package contents

The install archive contains the Core wheel, ten official module wheels, the
CMVue and SDK npm archives, an install manifest, and installation instructions.
The public source archive contains the framework, application examples, tests,
tools, and documentation from the isolated release staging tree.

The public source archive is built from the cleaned public source snapshot and
the fresh initial commit used by the GitHub and Gitee repositories. It contains
745 files. Three internal design-proposal CSS files were excluded during
release hygiene review. Framework and application implementation files were
compared with the accepted RC7 source package and retain the same contents
after line-ending normalization. Documentation links, the release-hygiene
scanner, and its packaging test fixture were updated for this distribution.

The install archive is the byte-preserved accepted RC7 installation artifact.
Its SHA-256 is
`985dff7bc9132b17af755d754137978adc62325e543f5fb70f7922e133e3b6d9` and it is
492,119 bytes. The public source archive digest and byte count are recorded in
the accompanying `SHA256SUMS` file.

The Release provides the source archive, install archive, `SHA256SUMS`, and
`RELEASE_NOTES.md`. Verify the downloaded files against `SHA256SUMS` before
use. Do not use an archive whose digest differs.

## Preview status and limits

CMStack 0.2.3 Developer Preview 1 is intended for local developer evaluation.
Current validation is primarily Windows-local. Linux full-application resource
certification, public deployment validation, and full production certification
are outside this release scope.

This release is a Developer Preview. It is not described as Stable, Production
Ready, or Enterprise Ready. Owner visual approval remains a manual review item.
CMStudio is a development-time tool and should not be present in ordinary
production builds. Apply schema changes explicitly. Before any production
migration, take a backup and verify the recovery path.

## Upgrade guidance

Use a fresh evaluation environment for this preview. Install the Core and module
wheels from the same release bundle and keep the matching CMVue and SDK archives
with the generated application. Do not mix artifacts from different versions.
Existing databases should be backed up before running migrations. This Developer
Preview does not promise a stable cross-version upgrade path.

## Release status and feedback

The public repositories are [GitHub](https://github.com/CouMon/CMStack) and
[Gitee](https://gitee.com/CouMon/CMStack). Both use the same cleaned source
commit and `v0.2.3-preview.1` tag. The matching Release pages provide the
source archive, install archive, `SHA256SUMS`, and `RELEASE_NOTES.md`.

Report reproducible issues through the [GitHub issue tracker](https://github.com/CouMon/CMStack/issues).
Include the product and component versions, Windows and Python
versions, exact reproduction steps, and relevant sanitized error output. Do not
attach credentials, database files, user records, or private logs.
