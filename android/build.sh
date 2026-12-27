#!/bin/bash
# Builds and signs dist/nokia-deck.apk. Tools are pinned, checked and kept in
# android/.tools; building means accepting Google's Android SDK licence:
# https://developer.android.com/studio/terms
set -euo pipefail
cd "$(dirname "$(readlink -f "$0")")"
T=$PWD/.tools
OUT=$T/out
KEYS=${XDG_CONFIG_HOME:-$HOME/.config}/nokia-deck/signing

fetch() { # name sha256 url
    mkdir -p "$T/dl"
    [ -f "$T/dl/$1" ] || curl -fL --progress-bar -o "$T/dl/$1" "$3"
    echo "$2  $T/dl/$1" | sha256sum -c --quiet - || { echo "Checksum mismatch: $1" >&2; exit 1; }
}
if [ ! -f "$T/ready" ]; then
    G=https://dl.google.com/android/repository
    fetch jdk.tar.gz bb8a93f9ae6e7a693b2b721e85dbeff26ae1a77447985a8d7afcdd9c7cf6222e \
        "https://github.com/adoptium/temurin21-binaries/releases/download/jdk-21.0.13.1%2B2/OpenJDK21U-jdk_x64_linux_hotspot_21.0.13.1_2.tar.gz"
    fetch build-tools.zip a7b5889e4a79fcf3b0976bef40d401f4240fb1eed891d9d91169da1111e11d78 "$G/build-tools_r36.1_linux.zip"
    fetch platform.zip 37607369a28c5b640b3a7998868d45898ebcb777565a0e85f9acf36f29631d2e "$G/platform-36_r02.zip"
    fetch zxing.jar 8d8064c1636fdaef7189dd9055c7d59950a8940a12f2293956446ec3c109fd82 \
        "https://repo1.maven.org/maven2/com/google/zxing/core/3.5.3/core-3.5.3.jar"
    mkdir -p "$T/jdk" "$T/build-tools" "$T/platform"
    tar -xzf "$T/dl/jdk.tar.gz" -C "$T/jdk" --strip-components=1
    unzip -qo "$T/dl/build-tools.zip" -d "$T/build-tools"
    unzip -qo "$T/dl/platform.zip" -d "$T/platform"
    touch "$T/ready"
fi
export JAVA_HOME=$T/jdk PATH=$T/jdk/bin:$PATH
BT=$(dirname "$(find "$T/build-tools" -name aapt2 | head -1)")
JAR=$(find "$T/platform" -name android.jar | head -1)
ZXING=$T/dl/zxing.jar

rm -rf "$OUT"
mkdir -p "$OUT"/{classes,dex,test,assets/web} ../dist
cp ../web/{deck.html,deck.css,deck.js,common.css,common.js,icon.svg} "$OUT/assets/web/"

"$BT/aapt2" compile --dir res -o "$OUT/res.zip"
"$BT/aapt2" link -o "$OUT/app.apk" -I "$JAR" --manifest AndroidManifest.xml -A "$OUT/assets" "$OUT/res.zip"
javac -nowarn -Xlint:-options -source 8 -target 8 -encoding UTF-8 -bootclasspath "$JAR:$BT/core-lambda-stubs.jar" -cp "$ZXING" \
    -d "$OUT/classes" src/dev/nokiadeck/app/*.java
find "$OUT/classes" -name '*.class' -print0 | xargs -0 "$BT/d8" --release --min-api 26 \
    --lib "$JAR" --output "$OUT/dex" "$ZXING"
(cd "$OUT/dex" && zip -q "$OUT/app.apk" classes.dex)

# The parts without Android classes, for tests/test_android.py.
javac -encoding UTF-8 -cp "$ZXING" -d "$OUT/test" \
    src/dev/nokiadeck/app/{Signer,QrDecoder}.java test/Check.java

if [ ! -f "$KEYS/release.jks" ]; then
    (umask 077; mkdir -p "$KEYS"; head -c 24 /dev/urandom | base64 > "$KEYS/password"
     keytool -genkeypair -keystore "$KEYS/release.jks" -storepass:file "$KEYS/password" -alias deck \
        -keyalg RSA -keysize 3072 -validity 10950 -dname "CN=Nokia Deck" 2>/dev/null)
    echo "Made a signing key in $KEYS. Back it up: updates need the same key."
fi
"$BT/zipalign" -f -P 16 4 "$OUT/app.apk" "$OUT/aligned.apk"
"$BT/apksigner" sign --ks "$KEYS/release.jks" --ks-pass "file:$KEYS/password" --ks-key-alias deck \
    --out ../dist/nokia-deck.apk "$OUT/aligned.apk"
rm -f ../dist/nokia-deck.apk.idsig
"$BT/apksigner" verify ../dist/nokia-deck.apk
echo "Built $(readlink -f ../dist/nokia-deck.apk) ($(du -h ../dist/nokia-deck.apk | cut -f1))"
