# Security maintenance

Report suspected security issues privately to the repository owner, without posting credentials, private media links or personal information.

## Release trust

The hardened development source rejects newer automatic and explicit updater installations unless an independently authenticated public signing key is pinned. This does not retroactively change prior published installers. Keep existing release artifacts immutable.

Before publishing a future signed version:

1. Establish a dedicated release signing key on a trusted, owner-controlled machine. Keep the private key out of the repository, release assets and CI logs.
2. Distribute its public key through a separately authenticated channel; users can pin that public key using the updater’s existing public-key pinning command.
3. Build and validate the versioned installer and source archive. Run the security and release checks. Use the offline signer in the version's source to bind the actual release tag, full commit SHA, asset hashes and sizes to a signed manifest.
4. Verify the manifest signature using the independently distributed public key. Publish the manifest and signature alongside the exact checked installer and archive. Do not replace a published release.
5. Test updating from a previous hardened installation with both a valid signed release and a missing or rejected signature. Do not publish without passing those tests.

Until the owner establishes and authenticates a public key and the matching signed assets, use independently verified manual installation instead. Never bypass signature checks.

## CI coverage

The read-only security workflow provides sanitizer checks on generated encoder frames, offline updater and privacy regression checks, dependency inventory and a reference Python dependency audit, and repository secret scanning. Python and OS packages actually installed on a user's Termux distribution may differ; the reference audit does not establish that all Android package versions are safe. The generated frame tests are a bounded smoke test, not exhaustive fuzzing.

Diagnostics and history are local and may still contain private viewing information. Review logs before sharing and use the application's history controls.
