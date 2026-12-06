# Phase 8 — Configuration as Code

**Status:** In progress. Arrchitect, Recyclarr and Authentik blueprints own the declared settings ([ADR-018](../decisions/018-arr-configuration-as-code.md)). Fresh-install checks and household outcomes remain open.

**Goal:** Rebuild the useful media platform, including internal application settings and valuable household state.

## 8.1 Prove empty-database bootstrap

- [ ] Produce a credential dependency map, including keys needed to start apps versus keys the apps create themselves.
- [ ] Verify first boot for Bazarr, Seerr and qBittorrent, not only a reconcile against existing databases.
- [ ] Resolve Bazarr's language profile on a fresh database. Its resource still names `profileId: 1`.
- [ ] Create required media directories in a separate storage-preparation step with NAS-compatible identity. Do not mount the entire media tree into every operator manager.
- [ ] Verify Authentik administrator bootstrap, secret injection, outpost creation and both OIDC clients against an empty database.
- [ ] Verify operator reconcile errors and repeated drift reach an external notification destination.
- [ ] Test application API payloads against the pinned applications. Schema-valid YAML and HTTP 2xx alone do not establish that a setting took effect.

## 8.2 Remove conflicting and obsolete ownership

- [ ] Confirm notification wiring has exactly one owner.
- [ ] Keep desired settings in Git and secrets in Vault; document intentional UI-only exceptions.
- [ ] Keep the supported CRD schemas and chart versions aligned in validation and Renovate.

## 8.3 Household media outcomes

- [ ] Verify Gluetun blocks download traffic before tunnel readiness and after tunnel loss; confirm forwarded-port updates reach qBittorrent.
- [ ] Run a request-to-playback acceptance test: Seerr request, acquisition, import, Jellyfin refresh, subtitles, hardware-assisted playback and resume.
- [ ] Verify new requests use the intended quality profile; existing library profile migration is a separately reviewed operation.
- [ ] Measure Jellyfin metadata/trickplay and media growth before changing local-path claims or adding plugins; requested PVC size is not enforcement.
- [ ] Evaluate Usenet only when acquisition failures justify another paid dependency and its secrets/network policy are defined.
- [ ] Evaluate retention in dry-run with explicit protected-content rules. Do not enable deletion until the household policy is reviewed.
- [ ] Add desired household UX features such as invites, watch analytics, collections and playback plugins after the core acceptance test passes.
- [ ] Keep public access in [Phase 3](phase-3-network.md) and verify video-preserving Tdarr behavior from [ADR-019](../decisions/019-transcode-policy.md).

## Definition of Done

A tested empty-database deployment plus a tested state restore yield working requests, import, playback and resume. Each setting has one owner, and any manual bootstrap exception is explicit and reproducible.
