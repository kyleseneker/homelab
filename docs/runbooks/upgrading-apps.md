# Upgrading Applications

Every upgrade is a Git commit. Argo CD rolls it out once it reaches `main`. Renovate opens most version bumps as pull requests ([Renovate](../infrastructure/renovate.md)).

## Reviewing a Renovate PR

1. Read the release notes between the current and the new version for breaking changes and migrations.
2. For a chart bump, run `make k8s-render`. CI runs it too.
3. Merge the PR. Argo CD syncs the change on its next poll of the repository.
4. Run the [post-upgrade checks](#post-upgrade-verification).

## Updating an Image Tag

For an app-template app, the tag is `image.tag` under `controllers.main.containers.main.image` in the app's `values.yml`. For example, in `k8s/clusters/homelabk8s01/apps/media/sonarr/values.yml`:

```yaml
controllers:
  main:
    containers:
      main:
        image:
          repository: lscr.io/linuxserver/sonarr
          tag: <new-version>
```

Commit and push:

```bash
git add k8s/clusters/homelabk8s01/apps/media/sonarr/values.yml
git commit -m "chore(media): upgrade sonarr to <new-version>"
git push
```

## Updating the Helm Chart Version

1. Check the chart's changelog for breaking changes. For app-template, see the [bjw-s releases page](https://github.com/bjw-s-labs/helm-charts/releases).
2. Update `chartVersion` in the app's `config.yml`. The app-template apps share one version, and Renovate bumps them together.
3. Commit and push.

!!! warning
    Helm chart major versions often change the values schema. Read the changelog and try the new version on a single application before updating them all.

## Upgrading Argo CD

Argo CD manages its own installation ([ADR-035](../decisions/035-argocd-self-management.md)). The install manifest URL in `k8s/components/argocd/kustomization.yml` pins the version, and merging a bump to it upgrades Argo CD. Upgrade one minor version at a time, and read the upstream upgrade notes for each. If a bad change leaves Argo CD unable to sync its own fix, run `make k8s-bootstrap` from a fixed commit ([GitOps](../architecture/gitops.md#self-management)).

## Rolling Back

Revert the commit that introduced the upgrade:

```bash
git revert <commit-hash>
git push
```

Argo CD syncs the application back to the previous version. Its UI rollback does not work here, because Argo CD refuses a rollback while automated sync is on, and every generated Application has it.

An app that migrated its database during the upgrade may not start on the older version. Restore its database from backup in that case ([Backup and Restore](backup-and-restore.md#restoring-local-path-application-databases)).

## Post-Upgrade Verification

After any upgrade:

1. Check that the pod is running:

    ```bash
    kubectl get pods -n media -l app.kubernetes.io/instance=sonarr
    ```

2. Check pod logs for errors:

    ```bash
    kubectl logs -n media -l app.kubernetes.io/instance=sonarr
    ```

3. Verify the web UI loads at the app's URL, such as `https://sonarr.home.seneker.io`.
4. Check that Argo CD reports the app `Synced` and `Healthy`.
