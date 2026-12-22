#!/bin/bash
# Removes the launcher and the schedules MintCare set up. Tweaks you applied stay until you switch them off in
# MintCare, and backups and their folders are never touched.
units="mintcare-maintenance mintcare-backup mintcare-alerts mintcare-guard"
for u in $units; do
  systemctl --user disable --now "$u.timer" "$u.service" 2>/dev/null || true
  rm -f "$HOME/.config/systemd/user/$u."{timer,service}
done
systemctl --user daemon-reload 2>/dev/null || true
rm -f "$HOME/.local/bin/mintcare" "$HOME/.local/share/applications/mintcare.desktop"
echo "MintCare launcher and schedules removed."
