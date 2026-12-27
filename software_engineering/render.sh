#!/bin/sh
# Renders every .puml next to itself as .png. Needs java and graphviz (dot).
set -eu
cd "$(dirname "$0")"
VERSION=1.2026.10
SHA256=e9bc9e6b2eb715e8c0c929f3dcb5fc1923be13f37599b09c293c66d354e88686
JAR=${PLANTUML_JAR:-.tools/plantuml-$VERSION.jar}
if [ -z "${PLANTUML_JAR:-}" ]; then
    mkdir -p .tools
    [ -f "$JAR" ] || curl -fsSL -o "$JAR" "https://github.com/plantuml/plantuml/releases/download/v$VERSION/plantuml-$VERSION.jar"
    echo "$SHA256  $JAR" | sha256sum -c - >/dev/null || { echo "PlantUML checksum mismatch" >&2; exit 1; }
fi
java -Djava.awt.headless=true -jar "$JAR" -tpng -nbthread auto [1-4]_*/*.puml
