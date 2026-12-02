# 0021 — Asset thumbnails and display names

- Status: approved by request · ledger 0021
- Depends on 0020 for the shared control template.

Show a small, lazy-loaded thumbnail beside each image in the Assets media library, using its processed local image. Give every image an editable display name, initially showing the existing name. Save the display name durably and use it wherever the UI identifies that asset in an image picker. Keep the original filename for reconversion, and keep the asset ID, paths, picture-set and overlay references unchanged. Handle unavailable previews gracefully. Keep existing library actions and comfortable phone hit targets without nesting another card around the thumbnail and name.

Verify upload and existing images, rename/reload and a second client, references surviving rename, reconversion using the original filename, and the missing-image fallback. Verify short-phone layout in Chromium and run the full suite and Ruff. If metadata or HTTP changes are necessary, use a narrowly scoped additive contract, preserve old backups and saved records, and independently review before rollout. Video preview and bulk renaming are out of scope.
