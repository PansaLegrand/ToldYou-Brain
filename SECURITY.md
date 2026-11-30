# Security policy

## Reporting a vulnerability

Please do not open a public issue for security problems. Use GitHub's private
vulnerability reporting ("Report a vulnerability" under the Security tab) once the
repository is public.

## Scope notes

- This repository never handles broker credentials; the executor does.
- Data-provider API keys belong in `.env` (git-ignored) or the environment, never in profiles,
  notebooks, or test fixtures.
- Strategy profiles are designed to be publishable and must contain no secrets.
