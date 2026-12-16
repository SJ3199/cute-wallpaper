#!/bin/sh
set -eu
cd "$(dirname "$0")/engine"
npm ci
npm test
