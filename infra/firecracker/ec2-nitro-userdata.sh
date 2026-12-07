#!/usr/bin/env bash
set -euo pipefail

# EC2 Nitro Metal (c6i.metal / ap-south-1) Firecracker v1.18 + Forgejo Runner v13.1 bootstrap
# Enforces default-deny egress except internal read-only package mirror (PyPI/npm/crates cache)
iptables -P FORWARD DROP
iptables -A FORWARD -s 172.16.0.0/16 -d 169.254.169.254/32 -j DROP
iptables -A FORWARD -s 172.16.0.0/16 -d 10.20.40.10/32 -p tcp --dport 443 -j ACCEPT
iptables -A FORWARD -s 172.16.0.0/16 -j DROP

modprobe kvm_intel || modprobe kvm_amd
systemctl enable --now fc-runner.service
