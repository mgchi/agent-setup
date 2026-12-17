# Security

## Reporting a vulnerability

Use GitHub's [private vulnerability reporting](https://github.com/mgchi/agent-setup/security/advisories/new)
for a way around the disclosure guard, unexpected data access, credential
exposure or any other security problem. Include the version, a small
reproduction with made-up data, what you expected and what happened.

Keep the details out of public issues until a fix is ready. Never attach real
private context, credentials, transcripts, local databases or account
configuration. If a credential leaked, revoke it with the provider: removing a
Git commit does not cancel the credential or erase copies others already have.

This project is maintained on a best-effort basis, with no guaranteed response
time. Security fixes go into the latest version.

## Trust and data boundaries

- Context is stored on your computer. The hosted lead model receives whatever
  context its session loads.
- Advisers receive a sanitized task, draft answer and evidence. Their sessions
  are temporary, and the provider's retention policy still applies.
- The disclosure checks are one layer of defense. They are no sandbox, and
  they cannot stop an agent from copying sensitive content into an allowed
  action.
- The installer edits your agent configuration, instruction files and hooks.
  Read it before you run it, and use `--home` to try it in isolation.
- Source refresh is opt-in and uses connectors you sign in to separately.
  Narrow what it reads before you turn it on.
- Anyone who can read your files can read stored context. Protect your
  account, file permissions, backups and disk encryption.

Keep secrets out of memory and review material before you share it. Move
private state with an encrypted transfer. The repository's ignore rules help
prevent accidental commits, but they cannot stop a forced add or content
pasted into a file.
