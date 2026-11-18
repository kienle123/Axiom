# Repository privacy

Local papers, databases, model credentials, backups, generated reports and screenshots belong outside version control. The repository ignores `.env`, `data/`, `output/`, `tmp/`, PDF fixtures and Git recovery bundles.

Use synthetic library identifiers and user-independent paths in tests and utilities. Keep personal account names, email addresses, library item keys and machine-specific setup logs out of committed files.

For development without personal contact information in commit metadata, configure a neutral identity in this checkout:

```sh
git config --local user.name 'Axiom contributors'
git config --local user.email 'contributors@example.invalid'
git config --local user.useConfigOnly true
```

The `.invalid` address is deliberately non-deliverable. These settings apply to this repository; they do not alter other projects or the user's GitHub account.

After a privacy-related history rewrite, use a fresh clone for other working copies. Merging or pushing old history can restore removed identifiers. Keep any local recovery copy private and excluded from Git.

GitHub may retain old cached commit views after branches are rewritten. See [GitHub's removal guidance](https://docs.github.com/en/authentication/keeping-your-account-and-data-secure/removing-sensitive-data-from-a-repository) for server-side cleanup.
