# Visualz show backups

A backup ZIP contains the committed Visualz configuration, registered media and saved camera photos for current picture sets. It is a show backup, not a Pi system image. It does not contain logs, device credentials or recordings from the USB recorder.

## Make a backup

Once the System control is available in your installed version, open **System → Download backup ZIP**. Save the timestamped ZIP on the device running the browser. Keep it somewhere other than the Pi if you want it available after an SD-card failure. A large archive needs space for a temporary copy on the Pi's Visualz data filesystem. Visualz leaves a 64 MiB reserve and removes the temporary file after the transfer or a failure.

If another backup is already running, wait for it to finish. If the Pi reports insufficient storage, make room on the Visualz data filesystem and retry. If it reports missing or unreadable media, check that the media still exists before relying on the backup.

## Restore on a compatible Visualz installation

1. Stop the Visualz service. Keep the current data directory as a separate copy.
2. Open `RESTORE.txt` from the ZIP. Follow its extraction command into a new, empty directory. The command reapplies the camera photo timestamps from the manifest, so Visualz restores the most recent photos in the right order.
3. Configure Visualz to use the extracted directory, with its normal service user able to read and write the files. If you move the extracted files, preserve their timestamps. Start Visualz and check the stage, input device selection and a sample of the media before a show.

Ordinary unzip restores the config and media, but some tools do not preserve the precision needed to order saved camera photos. Use the ZIP's included command when camera history matters.
