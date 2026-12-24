# Contributing

This is a personal homelab repo, but suggestions, bug reports and contributions are welcome.

## Getting Started

1. Fork the repository and clone your fork
2. Install the tools listed in [Prerequisites](docs/getting-started/prerequisites.md)
3. Install pre-commit hooks:
   ```bash
   pre-commit install
   ```
4. Install Ansible dependencies:
   ```bash
   make deps
   ```

## Development Workflow

1. Create a feature branch from `main`
2. Make your changes
3. Ensure pre-commit hooks pass (trailing whitespace, end-of-file, YAML syntax, yamllint, terraform fmt, gitleaks)
4. Validate Kubernetes manifests and run the unit tests:
   ```bash
   make k8s-render
   python3 -m unittest discover -s tests -v
   ```
5. Run `make docs` when editing docs. It fails on a broken link.
6. Open a pull request against `main`. Record what was verified locally and which deployment or recovery checks remain.

## Conventions

- **Kubernetes manifests**: most application workloads use the [bjw-s app-template](https://github.com/bjw-s-labs/helm-charts/tree/main/charts/library/common) Helm chart. Operators and platform components use their upstream charts, and backup and configuration resources are plain manifests ([ADR-008](docs/decisions/008-bjw-s-app-template.md)).
- **Commits** follow [Conventional Commits](https://www.conventionalcommits.org/) (e.g., `feat(sonarr): add readOnlyRootFilesystem`)
- **Secrets** never go in git. Use Vault and External Secrets Operator (see [secrets docs](docs/architecture/secrets.md)).

## Documentation

Docs are built with MkDocs and published at <https://kyle.seneker.io/homelab/> on every push to `main`. Titles and headings use title case. To preview locally, with Python 3.11 or later:

```bash
make docs-serve
```

## Questions?

Open an issue to discuss ideas, architecture decisions or suggestions.
