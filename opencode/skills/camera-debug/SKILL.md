---
name: camera-debug
description: >
  Debugging live Vivint cameras over tigerguard (SSH/command execution via UUID).
  Use this skill whenever the user wants to inspect a camera, check service
  health, read logs, change log levels, run on-device commands, or deploy local
  builds to a camera. Trigger on any mention of a camera UUID, "tiger", "tigerguard",
  debugging/inspecting a camera, running a command on a camera, or checking what's
  happening on a camera.
---

# Camera Debug

This skill covers everything needed to interact with and debug a live camera that
already has tigerguard installed.

## Prerequisites

Tigerguard must already be running on the camera. If it isn't, ask the user to
flash it first — you can't proceed without it. If you're unsure, check connection
status before running commands.

```bash
# Verify tigerguard is reachable
tiger system-id <camera-uuid>

# Check your own auth status if tiger commands fail
tiger auth status
```

## Connecting to a camera

Once tigerguard is up, the camera UUID acts as the host for both SSH and SCP.
No IP address or port needed.

```bash
# Interactive SSH session
ssh <camera-uuid>

# Run a single command and capture output
tiger run -c "<command>" <camera-uuid>

# Longer-running commands need an explicit timeout
tiger run -t 30 -c "<command>" <camera-uuid>

# Copy a file to the camera
scp <local-path> <camera-uuid>:<remote-path>

# Copy a file from the camera
scp <camera-uuid>:<remote-path> <local-path>
```

`tiger run` is preferred for scripted/automated use. The default timeout is
10 seconds — pass `-t <seconds>` for commands that take longer.

## Quick health snapshot

Run these first when a camera is behaving unexpectedly.

```bash
# Firmware version
tiger run -c "cat /etc/version" <camera-uuid>

# Failed services
tiger run -c "systemctl list-units --failed --no-pager" <camera-uuid>

# Uptime + load
tiger run -c "uptime" <camera-uuid>

# Disk usage on persistent + media partitions
tiger run -c "df -h /mnt/persistent /mnt/media /" <camera-uuid>

# Last 20 kernel messages
tiger run -t 15 -c "dmesg | tail -20" <camera-uuid>
```

## Inspecting services

```bash
# Status of a specific service
tiger run -c "systemctl status <service> --no-pager" <camera-uuid>

# Last 50 log lines for a service
tiger run -t 15 -c "journalctl -u <service> --no-pager -n 50" <camera-uuid>

# Follow logs live (requires an interactive SSH session, not tiger run)
ssh <camera-uuid>
journalctl -u <service> -f
```

Common services to check:

| Service | Purpose |
|---|---|
| `deploy-service` | Properties, packages, downloads, logging config, Firestore config |
| `mqtt_bridge` | Platform MQTT connection |
| `framework_app` | Main camera application framework |
| `mosquitto` | Local MQTT broker (many services depend on this) |
| `camera-analytics` | Analytics / detection |
| `portal_bridge` | Portal/P2P bridge |

If `mosquitto` is down, most other services will be broken too — check it first.

## Changing log levels at runtime

Log levels can be changed without restarting the service. The logging service
exposes an MQTT RPC interface:

```bash
# Set a facility to debug
tiger run -c "mqtt-shell 'vvnt.LoggingService.SetLogState{service: \"<service-name>\", facility: \"<facility>\", level: \"debug\"}'" <camera-uuid>

# Query current log level
tiger run -c "mqtt-shell 'vvnt.LoggingService.GetLogState{service: \"<service-name>\"}'" <camera-uuid>
```

Available levels (least → most verbose): `error`, `warn`, `info`, `debug`, `trace`.

For services that read `RUST_LOG` from a file instead:

```bash
# Write debug override (path varies by service)
tiger run -c "echo 'RUST_LOG=<crate>=debug' > /mnt/persistent/settings/debug/<service>" <camera-uuid>
# Then restart the service
tiger run -c "systemctl restart <service>" <camera-uuid>
```

## MQTT RPC calls

`mqtt-connect` is the preferred way to invoke MQTT RPC methods on-camera:

```bash
tiger run -c "mqtt-connect call <ServiceName> <MethodName> '<json-payload>'" <camera-uuid>

# Examples:
tiger run -c "mqtt-connect call MqttBridge GetMqttBridgeState" <camera-uuid>
tiger run -c "mqtt-connect call MqttBridge GetMetrics" <camera-uuid>
tiger run -c "mqtt-connect call MqttBridge SyncProperties" <camera-uuid>

# Enable full MQTT bridge metrics
tiger run -c "mqtt-connect call MqttBridge EnableFullMetricsReporting '{\"enable\": true}'" <camera-uuid>
```

`mqtt-shell` is lower-level (protobuf text format) and used for the logging service.

## Checking properties

```bash
# Deploy service properties via mqtt-connect
tiger run -c "mqtt-connect call PropertiesService Get '{\"key\": \"<property-key>\"}'" <camera-uuid>

# Config files on disk
tiger run -c "ls /etc/deploy-service/" <camera-uuid>
tiger run -c "ls /mnt/persistent/settings/deploy-service/" <camera-uuid>
```

## Deploying a local build to the camera

After building inside Docker (`ninja -C build-arm <target>`):

```bash
# Deploy all camera app shared libraries + framework_app binary
scripts/deploy_apps.sh <camera-uuid>

# Deploy a single binary manually
scp build-arm/src/camera-apps/<binary> <camera-uuid>:/usr/bin/
scp build-arm/src/camera-apps/<lib>.so <camera-uuid>:/usr/lib/

# Then restart the affected service
tiger run -c "systemctl restart <service>" <camera-uuid>
```

Note: `deploy_apps.sh` uses SCP with the UUID as the host, same as `ssh <camera-uuid>`.

## USB networking (fallback when tigerguard is unavailable)

If the camera can't reach tigerguard (e.g. broken WiFi), you can fall back to USB:

```bash
# On the camera
modprobe g_ether
nmcli connection modify "Wired connection 1" ipv4.method manual ipv4.addresses 10.11.20.2/24

# On your host — set the newly appeared USB NIC to:
# IP: 10.11.20.1/24 (via network GUI or nmcli)
nmcli connection modify "Wired connection 2" ipv4.method manual ipv4.addresses 10.11.20.1/24

# Then SSH directly by IP
ssh root@10.11.20.2
```

## Common debugging patterns

### Camera is unresponsive / not connecting

1. `tiger system-id <uuid>` — confirms tigerguard is reachable at all
2. `tiger auth status` — confirm your own tokens are fresh
3. `tiger run -c "systemctl list-units --failed --no-pager" <uuid>` — any crashed services?
4. `tiger run -c "systemctl status mosquitto --no-pager" <uuid>` — MQTT broker up?

### Service is crashing

```bash
# Recent logs around the crash
tiger run -t 15 -c "journalctl -u <service> --no-pager -n 100" <camera-uuid>

# Check if systemd has given up restarting it
tiger run -c "systemctl is-failed <service>" <camera-uuid>

# Reset failed state and try again
tiger run -c "systemctl reset-failed <service> && systemctl start <service>" <camera-uuid>
```

### Platform connectivity issues

```bash
# Check mqtt_bridge state
tiger run -c "mqtt-connect call MqttBridge GetMqttBridgeState" <camera-uuid>

# Check mqtt_bridge logs for backoff / disconnect reasons
tiger run -t 15 -c "journalctl -u mqtt_bridge --no-pager -n 50" <camera-uuid>
```

### Low disk space

```bash
tiger run -c "df -h" <camera-uuid>

# Media partition (DVR footage, deploy cache)
tiger run -c "du -sh /mnt/media/*" <camera-uuid>

# Persistent settings
tiger run -c "du -sh /mnt/persistent/*" <camera-uuid>
```
