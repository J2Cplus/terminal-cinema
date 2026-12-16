#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
SDK="${ANDROID_SDK_ROOT:-${ANDROID_HOME:?Android SDK required}}"
BT="$SDK/build-tools/35.0.0"
JAR="$SDK/platforms/android-35/android.jar"
mkdir -p build/classes build/dex ../dist
"$BT/aapt2" link -o build/base.apk -I "$JAR" --manifest AndroidManifest.xml
javac -source 8 -target 8 -classpath "$JAR" -d build/classes MainActivity.java
"$BT/d8" --lib "$JAR" --min-api 23 --output build/dex $(find build/classes -name '*.class')
zip -j build/base.apk build/dex/classes.dex
"$BT/zipalign" -f -p 4 build/base.apk build/aligned.apk
keytool -genkeypair -keystore build/preview.jks -alias preview -storepass previewonly -keypass previewonly -keyalg RSA -keysize 2048 -validity 365 -dname 'CN=Terminal Cinema Experimental Preview' -noprompt
"$BT/apksigner" sign --ks build/preview.jks --ks-pass pass:previewonly --key-pass pass:previewonly --out ../dist/cinema-arcade-preview.apk build/aligned.apk
"$BT/apksigner" verify --verbose --print-certs ../dist/cinema-arcade-preview.apk | tee ../dist/APK-VALIDATION.txt
"$BT/aapt" dump badging ../dist/cinema-arcade-preview.apk | grep -F "package: name='org.terminalcinema.arcade.preview'"
