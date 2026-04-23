# Deployment helpers

<!-- SPDX-License-Identifier: Apache-2.0 -->

## Systemd timers for mirror + digest

On a systemd-based hub host (the default for `scripts/deploy-aws.sh` output):

```sh
sudo cp deploy/mirror.systemd   /etc/systemd/system/starshard-mirror.service
sudo cp deploy/mirror.timer     /etc/systemd/system/starshard-mirror.timer
sudo cp deploy/digest.systemd   /etc/systemd/system/starshard-digest.service
sudo cp deploy/digest.timer     /etc/systemd/system/starshard-digest.timer
sudo systemctl daemon-reload
sudo systemctl enable --now starshard-mirror.timer starshard-digest.timer
```

Check status:

```sh
systemctl list-timers | grep starshard
journalctl -u starshard-mirror.service -n 50
```

## macOS (launchd)

On a Mac hub host, use launchd equivalents. Minimal example
`~/Library/LaunchAgents/com.starshard.mirror.plist`:

```xml
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN"
  "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key><string>com.starshard.mirror</string>
  <key>ProgramArguments</key>
  <array>
    <string>/usr/bin/env</string>
    <string>bash</string>
    <string>-lc</string>
    <string>cd ~/starshard-reference-impl && source .venv/bin/activate && set -a && . .env && set +a && python -m scripts.mirror</string>
  </array>
  <key>StartCalendarInterval</key>
  <dict><key>Hour</key><integer>3</integer><key>Minute</key><integer>0</integer></dict>
  <key>StandardOutPath</key><string>/tmp/starshard-mirror.out</string>
  <key>StandardErrorPath</key><string>/tmp/starshard-mirror.err</string>
</dict>
</plist>
```

Load: `launchctl load ~/Library/LaunchAgents/com.starshard.mirror.plist`.
