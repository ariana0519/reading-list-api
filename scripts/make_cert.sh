#!/usr/bin/env bash
# make_cert.sh - create a self-signed TLS certificate for the load balancer's
# IP address and store it in Kubernetes as the "readinglist-tls" Secret.
#
# Usage:  bash scripts/make_cert.sh 34.120.10.20     (your static IP)
#
# Browsers will show a "not trusted" warning because we signed it ourselves
# (no domain name = no free public certificate). The traffic is still fully
# encrypted with TLS. See README for the optional trusted-certificate upgrade.
set -euo pipefail
IP="${1:?Give the static IP address as the first argument}"
mkdir -p certs
MSYS_NO_PATHCONV=1 openssl req -x509 -nodes -days 365 -newkey rsa:2048 \
  -keyout certs/tls.key -out certs/tls.crt \
  -subj "/CN=$IP" -addext "subjectAltName=IP:$IP"
kubectl create secret tls readinglist-tls --cert=certs/tls.crt --key=certs/tls.key \
  --dry-run=client -o yaml | kubectl apply -f -
echo "TLS secret 'readinglist-tls' created for $IP"
