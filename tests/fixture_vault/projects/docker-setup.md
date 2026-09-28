---
title: Docker Setup Guide
tags: [docker, infra]
aliases: [container-setup]
---

# Docker Setup Guide

Getting containers running on the workstation.

## Installation

Install the engine and verify the daemon responds.

```bash
# this comment is not a heading
docker version
```

## Volumes

Persistent data lives on the home disk so it survives restarts.

### Backup strategy

Snapshot the volume directory nightly.
