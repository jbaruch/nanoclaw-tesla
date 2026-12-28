## Plugin release

For changes to `rules/` or `skills/`, include the reviewed ACR version in this PR.
Tessl auto-bumps on merge. Use the next patch above `.tessl-plugin/plugin.json`
for `agent-plugin.yaml` when both registries are aligned. For a catch-up release
use the current Tessl version if it exceeds both the ACR manifest and latest tag.

- [ ] Check the latest ACR tag against both manifests and explain any intentional version difference.
